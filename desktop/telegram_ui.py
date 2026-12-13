"""Connection dialog. Bot credentials stay local and are masked in the interface."""
import queue
import secrets
import threading
import tkinter as tk
from tkinter import ttk

from telegram_notifier import TelegramClient, TelegramError, TelegramSettings, validate_token


class TelegramDialog:
    def __init__(self, parent, settings, on_save):
        self.on_save = on_save
        self.parent = parent
        self.window = tk.Toplevel(parent)
        self.window.title("Telegram · ChronoPose")
        self.window.geometry("555x380")
        self.window.resizable(False, False)
        self.window.transient(parent)
        self.window.grab_set()
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.code = "CP-" + secrets.token_hex(4).upper()
        self.token = tk.StringVar(value=settings.token if settings else "")
        self.chat = tk.StringVar(value=str(settings.chat_id) if settings else "")
        self.delay = tk.StringVar(value=str(settings.stable_seconds) if settings else "0.6")
        self.status = tk.StringVar(value="Уведомления отправляются только в выбранный чат.")
        self.pending = queue.Queue(1)
        self.busy = False
        pane = ttk.Frame(self.window, padding=18)
        pane.pack(fill="both", expand=True)
        ttk.Label(pane, text="Telegram-уведомления", font=("Segoe UI", 17, "bold")).pack(anchor="w")
        ttk.Label(pane, text="1. Создайте бота через @BotFather (/newbot) и вставьте токен.",
                  wraplength=500).pack(anchor="w", pady=(12, 6))
        self.token_entry = ttk.Entry(pane, textvariable=self.token, show="•")
        self.token_entry.pack(fill="x")
        ttk.Label(pane, text=f"2. Откройте своего бота в Telegram и отправьте: /start {self.code}",
                  wraplength=500).pack(anchor="w", pady=(12, 4))
        row = ttk.Frame(pane)
        row.pack(fill="x")
        self.code_button = ttk.Button(row, text="Копировать команду", command=self.copy_code)
        self.code_button.pack(side="left")
        self.find_button = ttk.Button(row, text="Найти чат", command=self.find_chat)
        self.find_button.pack(side="left", padx=8)
        self.test_button = ttk.Button(row, text="Тестовое сообщение", command=self.test)
        self.test_button.pack(side="left")
        row = ttk.Frame(pane)
        row.pack(fill="x", pady=(12, 4))
        ttk.Label(row, text="ID чата").pack(side="left")
        self.chat_entry = ttk.Entry(row, textvariable=self.chat, width=20)
        self.chat_entry.pack(side="left", padx=8)
        ttk.Label(row, text="Подтверждение (с)").pack(side="left")
        self.delay_entry = ttk.Entry(row, textvariable=self.delay, width=5)
        self.delay_entry.pack(side="left", padx=6)
        ttk.Label(pane, textvariable=self.status, wraplength=500).pack(anchor="w", pady=(10, 8))
        bar = ttk.Frame(pane)
        bar.pack(fill="x", side="bottom")
        self.save_button = ttk.Button(bar, text="Включить", command=self.save, style="Accent.TButton")
        self.save_button.pack(side="right")
        self.disable_button = ttk.Button(bar, text="Отключить", command=self.disable)
        self.disable_button.pack(side="left")
        self.cancel_button = ttk.Button(bar, text="Отмена", command=self.close)
        self.cancel_button.pack(side="right", padx=8)

    def close(self):
        if not self.busy:
            self.window.destroy()

    def copy_code(self):
        self.window.clipboard_clear()
        self.window.clipboard_append(f"/start {self.code}")
        self.status.set("Команда скопирована.")

    def read_settings(self):
        try:
            chat = int(self.chat.get().strip())
            delay = float(self.delay.get().strip().replace(",", "."))
        except ValueError:
            raise ValueError("Введите числовой ID чата и время подтверждения.") from None
        return TelegramSettings(self.token.get().strip(), chat, delay)

    def set_busy(self, busy):
        self.busy = busy
        for widget in (self.token_entry, self.chat_entry, self.delay_entry,
                       self.find_button, self.test_button, self.save_button, self.disable_button, self.cancel_button):
            widget.configure(state="disabled" if busy else "normal")

    def run_network(self, action, callback):
        self.set_busy(True)
        self.status.set("Подключаемся к Telegram…")

        def worker():
            try:
                self.pending.put((True, action()))
            except TelegramError as exc:
                self.pending.put((False, str(exc)))
            except Exception:
                self.pending.put((False, "Ошибка подключения к Telegram."))

        def poll():
            if not self.window.winfo_exists():
                return
            try:
                ok, value = self.pending.get_nowait()
            except queue.Empty:
                self.window.after(100, poll)
                return
            self.set_busy(False)
            if ok:
                callback(value)
            else:
                self.status.set(value)

        threading.Thread(target=worker, daemon=True).start()
        self.window.after(100, poll)

    def find_chat(self):
        token = self.token.get().strip()
        try:
            validate_token(token)
        except ValueError as exc:
            self.status.set(str(exc))
            return

        def connected(chat):
            self.chat.set(str(chat))
            self.status.set("Чат найден. Можно отправить тест или включить уведомления.")

        self.run_network(lambda: TelegramClient(token).pair(self.code), connected)

    def test(self):
        try:
            settings = self.read_settings()
        except ValueError as exc:
            self.status.set(str(exc))
            return
        self.run_network(
            lambda: TelegramClient(settings.token).send(
                settings.chat_id, "ChronoPose: Telegram подключён. Тестовое сообщение."),
            lambda _: self.status.set("Тестовое сообщение принято Telegram."),
        )

    def save(self):
        try:
            settings = self.read_settings()
        except ValueError as exc:
            self.status.set(str(exc))
            return
        self.on_save(settings)
        self.window.destroy()

    def disable(self):
        self.on_save(None)
        self.window.destroy()
