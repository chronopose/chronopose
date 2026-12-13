"""Input sources, timeline and session export for the desktop application."""

import csv
import importlib.util
import json
import math
import queue
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen

import cv2
import numpy as np
from PIL import ImageGrab
from pose_overlay import Detector
from telegram_notifier import TelegramNotifier, TelegramSettings


@dataclass(frozen=True)
class Source:
    kind: str
    value: object


@dataclass(frozen=True)
class Options:
    record: bool = True
    realtime: bool = False
    skeleton: bool = True
    boxes: bool = True
    labels: bool = True
    backend: str = "Авто"
    gpu_python: str | None = None
    trt_dir: str | None = None
    telegram: TelegramSettings | None = None


def media_url(value):
    scheme = urlsplit(value).scheme.lower()
    if scheme not in {"http", "https", "rtsp", "rtsps", "rtmp", "rtmps"}:
        raise ValueError("Укажите ссылку HTTP(S), RTSP или RTMP.")
    host = (urlsplit(value).hostname or "").lower()
    if host in {"youtu.be", "youtube.com", "www.youtube.com", "m.youtube.com", "vimeo.com", "www.vimeo.com"}:
        executable = shutil.which("yt-dlp")
        if executable:
            command = [executable]
        elif importlib.util.find_spec("yt_dlp"):
            command = [str(Path(sys.executable).with_name("python.exe")), "-I", "-m", "yt_dlp"]
        else:
            raise ValueError("Для ссылки на YouTube/Vimeo нужен yt-dlp. Прямые ссылки работают сразу.")
        run = subprocess.run(
            [*command, "--no-playlist", "-f", "best[protocol^=http]/best", "-g", "--", value],
            capture_output=True,
            text=True,
            timeout=45,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        urls = run.stdout.strip().splitlines()
        if run.returncode or len(urls) != 1:
            raise ValueError("Не удалось получить прямой видеопоток. Проверьте доступность видео.")
        return urls[0]
    return value


class Capture:
    def __init__(self, source, stop=None):
        self.source = source
        self.stop = stop
        self.temp = None
        self.first = None
        self.cap = None
        self.fps = 30.0
        self.total = 0
        self.finite = source.kind == "file"
        if source.kind == "screen":
            return
        value = source.value
        if source.kind == "url":
            value = media_url(value)
            self.cap = cv2.VideoCapture(
                value, cv2.CAP_FFMPEG, [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 8000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000]
            )
        elif source.kind == "camera":
            self.cap = cv2.VideoCapture(int(value), cv2.CAP_DSHOW)
        else:
            self.cap = cv2.VideoCapture(str(value))
        if source.kind == "url" and urlsplit(value).scheme in {"http", "https"}:
            # Some MP4 servers do not support Range requests needed by FFmpeg.
            suffix = Path(urlsplit(value).path).suffix.lower()
            if suffix in {".mp4", ".m4v", ".mov", ".avi", ".mkv", ".webm", ".wmv", ".mts"}:
                ok, first = self.cap.read() if self.cap.isOpened() else (False, None)
                if ok:
                    self.first = first
                else:
                    self.cap.release()
                    self.temp = tempfile.TemporaryDirectory(prefix="chronopose-media-")
                    local = Path(self.temp.name) / ("video" + suffix)
                    try:
                        with urlopen(value, timeout=10) as response, local.open("wb") as output:
                            while True:
                                if self.stop is not None and self.stop.is_set():
                                    raise OSError("Загрузка отменена.")
                                chunk = response.read(1024 * 1024)
                                if not chunk:
                                    break
                                output.write(chunk)
                        self.cap = cv2.VideoCapture(str(local))
                        self.finite = True
                    except Exception:
                        self.close()
                        raise OSError("Не удалось загрузить видео по ссылке.") from None
        if not self.cap.isOpened():
            self.close()
            raise OSError("Источник видео не открывается. Проверьте путь, адрес и доступность.")
        raw_fps = self.cap.get(cv2.CAP_PROP_FPS)
        if math.isfinite(raw_fps) and 0 < raw_fps <= 240:
            self.fps = raw_fps
        count = self.cap.get(cv2.CAP_PROP_FRAME_COUNT)
        if source.kind in {"url", "file"} and math.isfinite(count) and 0 < count < 10**10:
            self.total = int(count)
            self.finite = True

    def read(self):
        if self.source.kind == "screen":
            rgb = ImageGrab.grab(bbox=self.source.value, all_screens=True)
            return True, cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)
        if self.first is not None:
            frame, self.first = self.first, None
            return True, frame
        return self.cap.read()

    def close(self):
        if self.cap is not None:
            self.cap.release()
        if self.temp is not None:
            self.temp.cleanup()
            self.temp = None


def latest(out, item):
    try:
        out.put_nowait(item)
    except queue.Full:
        try:
            out.get_nowait()
        except queue.Empty:
            pass
        out.put_nowait(item)


def process_session(source, folder, options, stop, pause, preview, result, events):
    capture = writer = detector = notifier = None
    folder = Path(folder)
    path = folder / datetime.now().strftime("ChronoPose_%Y-%m-%d_%H-%M-%S_%f")
    partial = path.with_suffix(".partial.mp4")
    processed = written = 0
    previous = None
    active = {}
    people = set()
    counts = Counter()
    transitions = Counter()
    elapsed = stamp = 0.0
    failure = None
    backend = ""
    try:
        capture = Capture(source, stop)
        detector = Detector(options.backend, options.gpu_python, stop, options.trt_dir)
        backend = detector.backend
        if options.telegram:
            descriptions = {"file": "видеофайл", "url": "сетевое видео", "camera": "камера", "screen": "экран"}
            notifier = TelegramNotifier(options.telegram, descriptions[source.kind], backend)
        folder.mkdir(parents=True, exist_ok=True)
        fps = capture.fps if capture.finite else 30.0
        output_size = None
        with path.with_suffix(".csv").open("w", newline="", encoding="utf-8-sig") as journal:
            csv_log = csv.writer(journal, delimiter=";")
            csv_log.writerow(("Время", "Секунда видео", "Человек", "Событие"))

            def log(at, person, action):
                csv_log.writerow(
                    (datetime.now().isoformat(sep=" ", timespec="milliseconds"), f"{at:.3f}", person, action)
                )
                journal.flush()
                events.put((f"{at:.2f}", person, action))

            start = time.monotonic()
            paused = 0.0
            log(0, "", "Начало анализа")
            while not stop.is_set():
                if pause.is_set():
                    pause_start = time.monotonic()
                    while pause.is_set() and not stop.wait(0.05):
                        pass
                    paused += time.monotonic() - pause_start
                    if stop.is_set():
                        break
                    if not capture.finite:
                        detector.tracks.clear()
                ok, frame = capture.read()
                if not ok:
                    if processed == 0:
                        raise OSError("Не удалось прочитать ни одного кадра.")
                    if not capture.finite and not stop.is_set():
                        failure = "Видеопоток прервался."
                    elif capture.total and processed < capture.total - 1:
                        failure = "Видео завершилось раньше ожидаемого."
                    break
                # Media clock for offline clips; active wall time for live frames.
                stamp = processed / capture.fps if capture.finite else time.monotonic() - start - paused
                h, w = frame.shape[:2]
                frame = frame[: h - h % 2, : w - w % 2].copy()
                detail = detector.annotate(frame, stamp, options.skeleton, options.boxes, options.labels)
                for person in active.keys() - detector.tracks.keys():
                    log(stamp, person, "Вышел из кадра")
                    del active[person]
                for person, action in detector.observations.items():
                    people.add(person)
                    counts[action] += 1
                    if active.get(person) != action:
                        transitions[action] += 1
                        log(stamp, person, action)
                        active[person] = action
                if notifier:
                    notifier.observe(stamp, detector.observations, detector.tracks.keys())
                if options.record:
                    if writer is None:
                        writer = cv2.VideoWriter(
                            str(partial),
                            cv2.CAP_FFMPEG,
                            cv2.VideoWriter_fourcc(*"mp4v"),
                            fps,
                            (frame.shape[1], frame.shape[0]),
                        )
                        output_size = (frame.shape[1], frame.shape[0])
                        if not writer.isOpened():
                            raise OSError("Не удалось создать MP4.")
                    encoded = (
                        frame if (frame.shape[1], frame.shape[0]) == output_size else cv2.resize(frame, output_size)
                    )
                    if capture.finite:
                        writer.write(encoded)
                        written += 1
                    else:
                        target = round(stamp * fps)
                        while written < target:
                            writer.write(previous if previous is not None else encoded)
                            written += 1
                previous = encoded if options.record else frame
                processed += 1
                elapsed = time.monotonic() - start - paused
                latest(
                    preview,
                    dict(
                        frame=frame,
                        detail=detail,
                        seconds=stamp,
                        fps=processed / max(elapsed, 0.001),
                        processed=processed,
                        total=capture.total,
                        people=len(people),
                        current=Counter(detector.observations.values()),
                    ),
                )
                if capture.finite and options.realtime:
                    stop.wait(max(0, min(1, start + paused + processed / capture.fps - time.monotonic())))
            if writer is not None and not capture.finite and previous is not None:
                target = max(written + 1, round(elapsed * fps))
                while written < target:
                    writer.write(previous)
                    written += 1
            log(stamp, "", "Конец анализа" if not failure else failure)

        if writer is not None:
            writer.release()
            writer = None
            check = cv2.VideoCapture(str(partial))
            try:
                if not check.read()[0]:
                    raise OSError("Записанное видео не читается.")
            finally:
                check.release()
            partial.rename(path.with_suffix(".mp4"))
    except Exception as exc:
        failure = str(exc)
    finally:
        if capture is not None:
            capture.close()
        if detector is not None:
            detector.close()
        if writer is not None:
            writer.release()
        telegram_summary = None
        if notifier:
            telegram_summary = notifier.finish(stamp, processed, len(people), error=bool(failure))
            events.put(
                (
                    f"{stamp:.2f}",
                    "",
                    "Telegram: отправлено "
                    + str(telegram_summary["sent"])
                    + ", ошибок "
                    + str(telegram_summary["failed"] + telegram_summary["dropped"] + telegram_summary["pending"]),
                )
            )
        if path.with_suffix(".csv").exists():
            summary = dict(
                source=source.kind,
                completed=failure is None and not stop.is_set(),
                error=failure,
                frames=processed,
                seconds=round(processed / capture.fps if capture and capture.finite else stamp, 3),
                processing_fps=round(processed / max(elapsed, 0.001), 2),
                backend=backend,
                tracks=len(people),
                detections=dict(counts),
                action_changes=dict(transitions),
            )
            if telegram_summary is not None:
                summary["telegram"] = telegram_summary
            try:
                path.with_suffix(".json").write_text(
                    json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            except OSError as exc:
                failure = failure or str(exc)
        result.put((failure is None, str(path), failure))
