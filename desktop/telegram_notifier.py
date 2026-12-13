"""Telegram delivery for ChronoPose. Network calls never run in the inference loop."""
import json
import queue
import re
import threading
import time
from dataclasses import dataclass, field
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class TelegramSettings:
    token: str = field(repr=False)
    chat_id: int
    stable_seconds: float = .6

    def __post_init__(self):
        validate_token(self.token)
        if not self.chat_id:
            raise ValueError("Укажите ID чата.")
        if not .1 <= self.stable_seconds <= 5:
            raise ValueError("Задержка подтверждения должна быть от 0,1 до 5 секунд.")


def validate_token(token):
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]{20,}", token):
        raise ValueError("Проверьте токен Telegram от BotFather.")


class TelegramError(RuntimeError):
    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


class TelegramClient:
    def __init__(self, token):
        validate_token(token)
        self._token = token

    def request(self, method, payload=None):
        data = json.dumps(payload or {}).encode("utf-8")
        request = Request(f"https://api.telegram.org/bot{self._token}/{method}",
                          data=data, headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=6) as response:
                result = json.load(response)
        except HTTPError as exc:
            try:
                result = json.loads(exc.read())
            except (ValueError, OSError):
                result = {}
            code = exc.code
            if code == 429:
                retry = result.get("parameters", {}).get("retry_after", 1)
                raise TelegramError("Telegram ограничил частоту сообщений.", retry_after=retry) from None
            messages = {
                400: "Telegram отклонил запрос. Проверьте ID чата.",
                401: "Токен Telegram неверен.",
                403: "Бот не имеет доступа к чату. Откройте его и нажмите Start.",
                409: "У бота уже есть обработчик обновлений. Укажите ID чата вручную.",
            }
            raise TelegramError(messages.get(code, f"Ошибка Telegram HTTP {code}."),
                                retry_after=1 if 500 <= code < 600 else None) from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise TelegramError("Не удалось получить ответ Telegram. Проверьте интернет и доступность API.") from None
        if not result.get("ok"):
            raise TelegramError("Telegram отклонил запрос.")
        return result.get("result")

    def send(self, chat_id, text):
        self.request("sendMessage", {"chat_id": chat_id, "text": text})

    def pair(self, code):
        self.request("getMe")
        updates = self.request("getUpdates", {"limit": 100, "timeout": 0, "allowed_updates": ["message"]})
        for update in reversed(updates):
            message = update.get("message", {})
            if message.get("text", "").strip() not in (code, f"/start {code}"):
                continue
            chat = message.get("chat", {})
            if chat.get("id"):
                return int(chat["id"])
        raise TelegramError("Код не найден. Отправьте его боту и нажмите «Найти чат» ещё раз.")


def timeline(stamp):
    minutes, seconds = divmod(max(0., stamp), 60)
    return f"{int(minutes):02}:{seconds:04.1f}"


@dataclass
class TrackState:
    candidate: str | None
    since: float
    last_sent: str | None = None


class TelegramNotifier:
    def __init__(self, settings, source, backend, client=None):
        self.settings = settings
        self.client = client or TelegramClient(settings.token)
        self.tracks = {}
        self.events = queue.Queue(maxsize=256)
        self.finished = threading.Event()
        self.abort = threading.Event()
        self.counts = {"sent": 0, "failed": 0, "dropped": 0, "queued": 0}
        self.last_error = None
        self.thread = threading.Thread(target=self._run, name="telegram-notifications", daemon=True)
        self.thread.start()
        self.enqueue(f"Начало анализа · {source} · {backend}")

    def enqueue(self, message):
        try:
            self.events.put_nowait(message)
            self.counts["queued"] += 1
        except queue.Full:
            self.counts["dropped"] += 1

    def observe(self, stamp, observations, active_ids):
        for track_id in self.tracks.keys() - set(active_ids):
            state = self.tracks.pop(track_id)
            if state.last_sent is not None:
                self.enqueue(f"{timeline(stamp)} · Объект #{track_id} вышел из кадра")
        for track_id in self.tracks.keys() - observations.keys():
            state = self.tracks[track_id]
            state.candidate = None
        for track_id, action in observations.items():
            state = self.tracks.setdefault(track_id, TrackState(action, stamp))
            if state.candidate != action:
                state.candidate, state.since = action, stamp
            if action == state.last_sent or stamp-state.since < self.settings.stable_seconds:
                continue
            if state.last_sent is None:
                event = f"Объект #{track_id} появился в кадре: {action}"
            else:
                event = f"Объект #{track_id}: {action} (до этого: {state.last_sent})"
            self.enqueue(f"{timeline(stamp)} · {event}")
            state.last_sent = action

    def finish(self, stamp, frames, people, error=False):
        state = "Анализ прерван с ошибкой" if error else "Анализ завершён"
        self.enqueue(f"{timeline(stamp)} · {state}. Кадров: {frames}, треков: {people}.")
        self.finished.set()
        self.thread.join(timeout=8)
        if self.thread.is_alive():
            self.abort.set()
        result = dict(self.counts)
        result["pending"] = max(0, result["queued"]-result["sent"]-result["failed"])
        result["last_error"] = self.last_error
        return result

    def _run(self):
        while not self.abort.is_set():
            try:
                first = self.events.get(timeout=.15)
            except queue.Empty:
                if self.finished.is_set():
                    return
                continue
            batch = [first]
            deadline = time.monotonic()+.9
            while len(batch)<16 and not self.abort.is_set():
                if self.finished.is_set():
                    try:
                        batch.append(self.events.get_nowait())
                    except queue.Empty:
                        break
                else:
                    remaining = deadline-time.monotonic()
                    if remaining <= 0:
                        break
                    try:
                        batch.append(self.events.get(timeout=remaining))
                    except queue.Empty:
                        break
            message = "ChronoPose\n" + "\n".join(batch)
            for attempt in range(2):
                if self.abort.is_set():
                    return
                try:
                    self.client.send(self.settings.chat_id, message)
                except TelegramError as exc:
                    if exc.retry_after is not None and attempt == 0:
                        self.abort.wait(min(5, max(1, float(exc.retry_after))))
                        continue
                    self.counts["failed"] += len(batch)
                    self.last_error = str(exc)
                    break
                except Exception:
                    self.counts["failed"] += len(batch)
                    self.last_error = "Не удалось отправить уведомление."
                    break
                else:
                    self.counts["sent"] += len(batch)
                    break
            # Limit each chat to approximately one message per second.
            self.abort.wait(1)
