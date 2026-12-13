"""ChronoPose desktop video analysis."""

import ctypes
import os
import queue
import sys
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import cv2
from PIL import Image, ImageTk

sys.path.insert(0, str(Path(__file__).resolve().parent))
from action_head import NAMES
from backend_runtime import BACKENDS
from telegram_ui import TelegramDialog
from video_session import Options, Source, process_session

BG = "#0c111b"
PANEL = "#141d2b"
SURFACE = "#1c293b"
BORDER = "#28394b"
FG = "#e8eef5"
MUTED = "#96a9bb"
ACCENT = "#64d6ec"
ACTION_COLORS = ("#65cbe4", "#b1a1f4", "#63d6ad", "#f0bc72", "#94a6b6")
JOURNAL_ROWS = 1000


class App:
    def __init__(self, root):
        self.root = root
        root.title("ChronoPose  |  Video Analytics")
        root.geometry("1280x820")
        root.minsize(1000, 740)
        root.configure(bg=BG)
        self.source = None
        self.area = None
        self.stop_event = None
        self.pause_event = threading.Event()
        self.closing = False
        self.folder = Path.home() / "Videos" / "ChronoPose"
        self.preview = queue.Queue(1)
        self.result = queue.Queue()
        self.events = queue.SimpleQueue()
        self.frame = None
        self.entries = []
        self.configure_styles()

        # Global header and live connection state.
        header = tk.Frame(root, bg=BG)
        header.pack(fill="x", padx=22, pady=(17, 12))
        brand = tk.Frame(header, bg=BG)
        brand.pack(side="left")
        icon = tk.Canvas(brand, width=36, height=36, bg=BG, highlightthickness=0)
        icon.pack(side="left", padx=(0, 10))
        icon.create_polygon(18, 1, 34, 9, 34, 27, 18, 35, 2, 27, 2, 9, fill="#18394a", outline=ACCENT, width=1.4)
        icon.create_line(9, 24, 18, 10, 27, 24, fill=ACCENT, width=2.4)
        for x, y in ((9, 24), (18, 10), (27, 24)):
            icon.create_oval(x - 2, y - 2, x + 2, y + 2, fill=ACCENT, outline="")
        ttk.Label(brand, text="ChronoPose", font=("Segoe UI", 23, "bold")).pack(side="left")
        ttk.Label(brand, text="  /  v0.3.1", style="Muted.TLabel").pack(side="left", pady=(9, 0))
        self.status = tk.StringVar(value="Выберите источник видео")
        ttk.Label(header, textvariable=self.status, style="Status.TLabel").pack(side="right")
        self.telegram_settings = None
        self.telegram_button = ttk.Button(header, text="Telegram · выкл", command=self.open_telegram)
        self.telegram_button.pack(side="right", padx=(0, 12))

        workspace = tk.Frame(root, bg=BG)
        workspace.pack(fill="both", expand=True, padx=20, pady=(0, 16))
        workspace.grid_columnconfigure(1, weight=1)
        workspace.grid_rowconfigure(0, weight=1)

        # Sidebar: sources and processing settings.
        sidebar = self.card(workspace)
        sidebar.configure(width=245)
        sidebar.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        sidebar.grid_propagate(False)
        sidebar.pack_propagate(False)
        self.section(sidebar, "ИСТОЧНИК")
        self.source_buttons = []
        self.source_text = tk.StringVar(value="Источник не выбран")
        for text, command in (
            ("Область экрана", self.choose),
            ("Открыть видеофайл", self.choose_file),
            ("Видео по ссылке", self.choose_url),
            ("Камера", self.choose_camera),
        ):
            button = ttk.Button(sidebar, text=text, command=command, style="Sidebar.TButton")
            button.pack(fill="x", padx=14, pady=3)
            self.source_buttons.append(button)
        tk.Label(
            sidebar,
            textvariable=self.source_text,
            bg=SURFACE,
            fg=FG,
            font=("Segoe UI", 10),
            wraplength=198,
            anchor="w",
            justify="left",
            padx=9,
            pady=10,
        ).pack(fill="x", padx=14, pady=(9, 0))
        self.section(sidebar, "ВЫЧИСЛЕНИЯ")
        self.backend = tk.StringVar(value="Авто")
        self.backend_box = ttk.Combobox(sidebar, textvariable=self.backend, state="readonly", values=BACKENDS, height=8)
        self.backend_box.pack(fill="x", padx=14, pady=(0, 6))
        self.gpu_python = None
        self.gpu_text = tk.StringVar(value="GPU Python: авто")
        self.gpu_button = ttk.Button(
            sidebar, text="GPU-окружение…", command=self.choose_gpu_python, style="Sidebar.TButton"
        )
        self.gpu_button.pack(fill="x", padx=14, pady=3)
        self.trt_dir = None
        self.trt_button = ttk.Button(sidebar, text="TensorRT SDK…", command=self.choose_trt, style="Sidebar.TButton")
        self.trt_button.pack(fill="x", padx=14, pady=3)
        ttk.Label(sidebar, textvariable=self.gpu_text, style="MutedPanel.TLabel", wraplength=200).pack(
            anchor="w", padx=14, pady=(2, 0)
        )
        self.section(sidebar, "АНАЛИЗ И ЗАПИСЬ")
        self.flags = {}
        self.option_widgets = [self.gpu_button, self.trt_button, self.telegram_button]
        for key, title, default in (
            ("record", "Запись MP4", True),
            ("realtime", "Реальное время", False),
            ("skeleton", "Скелет", True),
            ("boxes", "Рамки", True),
            ("labels", "Подписи", True),
        ):
            var = tk.BooleanVar(value=default)
            self.flags[key] = var
            widget = ttk.Checkbutton(sidebar, text=title, variable=var, style="Panel.TCheckbutton")
            widget.pack(anchor="w", padx=14, pady=3)
            self.option_widgets.append(widget)

        # Central workspace. The video expands while the toolbar stays compact.
        main = tk.Frame(workspace, bg=BG)
        main.grid(row=0, column=1, sticky="nsew")
        player = self.card(main)
        player.pack(fill="both", expand=True)
        player_top = tk.Frame(player, bg=PANEL)
        player_top.pack(fill="x", padx=14, pady=12)
        ttk.Label(player_top, text="Видео", style="PanelTitle.TLabel").pack(side="left")
        self.fit = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            player_top, text="Пропорции", variable=self.fit, command=self.render, style="Panel.TCheckbutton"
        ).pack(side="right")
        self.view = tk.Canvas(player, bg="#080d14", highlightthickness=0)
        self.view.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        self.image_item = self.view.create_image(0, 0, anchor="nw")
        self.placeholder = self.view.create_text(
            0, 0, text="Выберите источник видео", fill=MUTED, font=("Segoe UI", 14, "bold")
        )
        self.view.bind("<Configure>", lambda event: self.render())
        self.progress = ttk.Progressbar(player, mode="determinate", style="Video.Horizontal.TProgressbar")
        self.progress.pack(fill="x", padx=10, pady=(0, 9))

        controls = self.card(main)
        controls.pack(fill="x", pady=(12, 0))
        bar = tk.Frame(controls, bg=PANEL)
        bar.pack(fill="x", padx=10, pady=10)
        self.run = ttk.Button(bar, text="▶  Начать", command=self.start, state="disabled", style="Accent.TButton")
        self.run.pack(side="left", padx=(0, 6))
        self.pause = ttk.Button(bar, text="Пауза", command=self.toggle_pause, state="disabled")
        self.pause.pack(side="left", padx=3)
        self.end = ttk.Button(bar, text="Стоп", command=self.stop, state="disabled", style="Stop.TButton")
        self.end.pack(side="left", padx=3)
        self.snapshot = ttk.Button(bar, text="Снимок", command=self.take_snapshot, state="disabled")
        self.snapshot.pack(side="right")

        output_bar = tk.Frame(controls, bg=PANEL)
        output_bar.pack(fill="x", padx=10, pady=(0, 9))
        self.dest = ttk.Button(output_bar, text="Папка", command=self.pick_folder)
        self.dest.pack(side="left")
        ttk.Button(output_bar, text="Открыть", command=self.open_folder).pack(side="left", padx=5)
        self.output = tk.StringVar(value=str(self.folder))
        ttk.Label(output_bar, textvariable=self.output, style="MutedPanel.TLabel", wraplength=350).pack(
            side="left", padx=5
        )

        journal_bar = tk.Frame(main, bg=BG)
        journal_bar.pack(fill="x", pady=(10, 0))
        self.journal_toggle = ttk.Button(journal_bar, text="Показать журнал", command=self.toggle_journal)
        self.journal_toggle.pack(side="left")
        self.filter = tk.StringVar(value="Все события")
        filter_box = ttk.Combobox(
            journal_bar,
            textvariable=self.filter,
            state="readonly",
            width=17,
            values=("Все события", *NAMES, "не видно", "Вышел из кадра"),
        )
        filter_box.pack(side="right")
        filter_box.bind("<<ComboboxSelected>>", lambda event: self.refresh_journal())
        self.journal = self.card(main)
        columns = ("time", "person", "action")
        self.log = ttk.Treeview(self.journal, columns=columns, show="headings", height=5)
        for column, title, width in zip(columns, ("Секунда", "Человек", "Событие"), (85, 85, 220)):
            self.log.heading(column, text=title, anchor="w")
            self.log.column(column, width=width, stretch=column == "action")
        scroll = ttk.Scrollbar(self.journal, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y", pady=5)
        self.log.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=5)

        # Right column: the live per-state summary.
        stats = self.card(workspace)
        stats.configure(width=204)
        stats.grid(row=0, column=2, sticky="nsew", padx=(12, 0))
        stats.pack_propagate(False)
        self.section(stats, "В КАДРЕ")
        self.action_vars = {}
        for action, color in zip((*NAMES, "не видно"), ACTION_COLORS):
            val = tk.StringVar(value="0")
            self.action_vars[action] = val
            row = tk.Frame(stats, bg=SURFACE, height=45)
            row.pack(fill="x", padx=10, pady=4)
            row.pack_propagate(False)
            tk.Frame(row, bg=color, width=3).pack(side="left", fill="y")
            tk.Label(row, text=action.capitalize(), bg=SURFACE, fg=FG, font=("Segoe UI", 10)).pack(side="left", padx=8)
            tk.Label(row, textvariable=val, bg=SURFACE, fg=color, font=("Segoe UI", 16, "bold")).pack(
                side="right", padx=9
            )
        self.section(stats, "СЕАНС")
        self.metrics = tk.StringVar(value="Кадры: 0\nТреки: 0\nFPS: —")
        ttk.Label(stats, textvariable=self.metrics, style="Panel.TLabel", justify="left", font=("Segoe UI", 12)).pack(
            anchor="w", padx=14, pady=(4, 8)
        )
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(20, self.poll)

    @staticmethod
    def card(parent):
        return tk.Frame(parent, bg=PANEL, highlightbackground=BORDER, highlightthickness=1)

    @staticmethod
    def section(parent, title):
        tk.Label(parent, text=title, bg=PANEL, fg=MUTED, font=("Segoe UI", 9, "bold"), anchor="w").pack(
            fill="x", padx=14, pady=(16, 7)
        )

    def configure_styles(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG, foreground=FG, font=("Segoe UI", 10))
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("Panel.TLabel", background=PANEL, foreground=FG)
        style.configure("PanelTitle.TLabel", background=PANEL, foreground=FG, font=("Segoe UI", 12, "bold"))
        style.configure("MutedPanel.TLabel", background=PANEL, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("Status.TLabel", background=SURFACE, foreground=ACCENT, padding=(12, 8))
        style.configure(
            "TButton",
            background=SURFACE,
            foreground=FG,
            bordercolor=BORDER,
            lightcolor=SURFACE,
            darkcolor=SURFACE,
            padding=(10, 7),
            font=("Segoe UI", 10),
        )
        style.map(
            "TButton",
            background=[("disabled", PANEL), ("pressed", "#2c4155"), ("active", "#263a4e")],
            foreground=[("disabled", "#65798b")],
        )
        style.configure("Sidebar.TButton", anchor="w", padding=(9, 7))
        style.configure("Selected.Sidebar.TButton", background="#253e50", foreground=ACCENT, bordercolor="#3b8fa3")
        style.map(
            "Selected.Sidebar.TButton",
            background=[("disabled", PANEL), ("active", "#31576a")],
            foreground=[("disabled", MUTED)],
        )
        style.configure("Accent.TButton", background=ACCENT, foreground="#0c2230", font=("Segoe UI", 10, "bold"))
        style.map(
            "Accent.TButton",
            background=[("disabled", "#263b4b"), ("active", "#96e5f4")],
            foreground=[("disabled", "#71919f")],
        )
        style.configure("Stop.TButton", foreground="#f19b9b")
        style.configure(
            "Panel.TCheckbutton",
            background=PANEL,
            foreground=FG,
            indicatorbackground=SURFACE,
            indicatorforeground=ACCENT,
            font=("Segoe UI", 10),
            padding=1,
        )
        style.map(
            "Panel.TCheckbutton",
            background=[("active", PANEL)],
            foreground=[("disabled", "#627283")],
            indicatorbackground=[("selected", ACCENT)],
        )
        style.configure(
            "TCombobox",
            fieldbackground=SURFACE,
            background=SURFACE,
            foreground=FG,
            selectbackground=SURFACE,
            selectforeground=FG,
            bordercolor=BORDER,
            arrowcolor=ACCENT,
            padding=6,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", SURFACE), ("disabled", PANEL)],
            foreground=[("readonly", FG), ("disabled", MUTED)],
        )
        self.root.option_add("*TCombobox*Listbox.background", SURFACE)
        self.root.option_add("*TCombobox*Listbox.foreground", FG)
        self.root.option_add("*TCombobox*Listbox.selectBackground", "#31576a")
        style.configure(
            "Video.Horizontal.TProgressbar",
            background=ACCENT,
            troughcolor=SURFACE,
            bordercolor=SURFACE,
            lightcolor=ACCENT,
            darkcolor=ACCENT,
            thickness=5,
        )
        style.configure(
            "Treeview",
            background=PANEL,
            fieldbackground=PANEL,
            foreground=FG,
            rowheight=25,
            bordercolor=BORDER,
            font=("Segoe UI", 10),
        )
        style.configure(
            "Vertical.TScrollbar",
            background=SURFACE,
            troughcolor=PANEL,
            bordercolor=BORDER,
            arrowcolor=MUTED,
            lightcolor=SURFACE,
            darkcolor=SURFACE,
        )
        style.configure(
            "Treeview.Heading", background=SURFACE, foreground=MUTED, font=("Segoe UI", 10, "bold"), relief="flat"
        )
        style.map("Treeview", background=[("selected", "#31576a")], foreground=[("selected", FG)])

    def open_telegram(self):
        TelegramDialog(self.root, self.telegram_settings, self.set_telegram)

    def set_telegram(self, settings):
        self.telegram_settings = settings
        self.telegram_button.configure(
            text="Telegram · вкл" if settings else "Telegram · выкл", style="Accent.TButton" if settings else "TButton"
        )

    def set_source(self, source, title):
        self.source = source
        for kind, button in zip(("screen", "file", "url", "camera"), self.source_buttons):
            button.configure(style="Selected.Sidebar.TButton" if source.kind == kind else "Sidebar.TButton")
        self.source_text.set(title)
        self.run.configure(state="normal")
        self.status.set("Готово к анализу")

    def choose_trt(self):
        path = filedialog.askdirectory(title="Папка SDK TensorRT 10.9")
        if path:
            self.trt_dir = path
            self.trt_button.configure(text="TensorRT SDK ✓")

    def choose_gpu_python(self):
        path = filedialog.askopenfilename(title="Python GPU-окружения", filetypes=[("Python", "python.exe")])
        if path:
            self.gpu_python = path
            self.gpu_text.set(f"GPU Python: {Path(path).parent.parent.name}")

    def choose_file(self):
        path = filedialog.askopenfilename(
            title="Открыть видео",
            filetypes=[("Видео", "*.mp4 *.avi *.mkv *.mov *.webm *.m4v *.mts *.wmv"), ("Все файлы", "*.*")],
        )
        if path:
            self.set_source(Source("file", path), f"Файл · {Path(path).name}")

    def choose_url(self):
        url = simpledialog.askstring(
            "Видео по ссылке",
            "Прямая ссылка на видео, HLS или RTSP/RTMP:\nYouTube/Vimeo — если доступен прямой поток",
            parent=self.root,
        )
        if url and url.strip():
            self.set_source(Source("url", url.strip()), "Видео · сетевой источник")

    def choose_camera(self):
        index = simpledialog.askinteger(
            "Камера", "Номер камеры (0 — основная):", minvalue=0, maxvalue=32, initialvalue=0, parent=self.root
        )
        if index is not None:
            self.set_source(Source("camera", index), f"Камера · {index}")

    def toggle_journal(self):
        if self.journal.winfo_manager():
            self.journal.pack_forget()
            self.journal_toggle.configure(text="Показать журнал")
        else:
            self.journal.pack(fill="x", pady=(8, 0))
            self.journal_toggle.configure(text="Свернуть журнал")
            self.log.yview_moveto(1)

    def refresh_journal(self):
        self.log.delete(*self.log.get_children())
        for entry in self.entries:
            if self.filter.get() in ("Все события", entry[2]):
                self.log.insert("", "end", values=entry)
        self.log.yview_moveto(1)

    def render(self):
        width, height = self.view.winfo_width(), self.view.winfo_height()
        if self.frame is None:
            self.view.coords(self.placeholder, width // 2, height // 2)
            return
        if min(width, height) < 2:
            return
        self.view.itemconfigure(self.placeholder, state="hidden")
        if self.fit.get():
            h, w = self.frame.shape[:2]
            ratio = min(width / w, height / h)
            w, h = max(1, int(w * ratio)), max(1, int(h * ratio))
        else:
            w, h = width, height
        rgb = cv2.cvtColor(cv2.resize(self.frame, (w, h)), cv2.COLOR_BGR2RGB)
        self.photo = ImageTk.PhotoImage(Image.fromarray(rgb))
        self.view.coords(self.image_item, (width - w) // 2, (height - h) // 2)
        self.view.itemconfigure(self.image_item, image=self.photo)

    def pick_folder(self):
        path = filedialog.askdirectory(title="Папка результатов")
        if path:
            self.folder = Path(path)
            self.output.set(path)

    def open_folder(self):
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            os.startfile(self.folder)
        except OSError as exc:
            messagebox.showerror("ChronoPose", str(exc))

    def take_snapshot(self):
        if self.frame is None:
            return
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            path = self.folder / datetime.now().strftime("ChronoPose_%Y-%m-%d_%H-%M-%S_%f.png")
            Image.fromarray(cv2.cvtColor(self.frame, cv2.COLOR_BGR2RGB)).save(path)
            self.output.set(str(path))
        except OSError as exc:
            messagebox.showerror("ChronoPose", str(exc))

    def choose(self):
        self.root.withdraw()
        self.root.after(180, self.overlay)

    def overlay(self):
        user = ctypes.windll.user32
        x, y, w, h = [user.GetSystemMetrics(k) for k in (76, 77, 78, 79)]
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.attributes("-alpha", 0.38)
        win.geometry(f"{w}x{h}+0+0")
        canvas = tk.Canvas(win, cursor="crosshair", bg="#07121f", highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        canvas.create_text(
            w // 2, 55, text="Обведите область мышью   ·   Esc — отмена", fill="white", font=("Segoe UI", 20, "bold")
        )
        win.update_idletasks()
        user.SetWindowPos(user.GetParent(win.winfo_id()), -1, x, y, w, h, 0x0040)
        point = []

        def finish(event=None):
            win.destroy()
            self.root.deiconify()
            self.root.lift()

        def down(e):
            point[:] = [e.x_root, e.y_root]

        def drag(e):
            if point:
                canvas.delete("selection")
                canvas.create_rectangle(
                    point[0] - x, point[1] - y, e.x_root - x, e.y_root - y, outline="white", width=4, tags="selection"
                )

        def up(e):
            if not point:
                return
            left, r = sorted((point[0], e.x_root))
            t, b = sorted((point[1], e.y_root))
            r -= (r - left) % 2
            b -= (b - t) % 2
            if r - left >= 16 and b - t >= 16:
                self.area = (left, t, r, b)
                self.set_source(Source("screen", self.area), f"Экран · {r - left} × {b - t}")
                self.run.configure(state="normal")
                self.status.set(f"Область {r - left} × {b - t} пикс.   ·   Готово к записи")
            else:
                self.status.set("Выберите область не меньше 16 × 16 пикс.")
            finish()

        canvas.bind("<ButtonPress-1>", down)
        canvas.bind("<B1-Motion>", drag)
        canvas.bind("<ButtonRelease-1>", up)
        win.bind("<Escape>", finish)
        win.focus_force()
        win.grab_set()

    def start(self):
        if self.stop_event or not self.source:
            return
        self.entries.clear()
        self.refresh_journal()
        self.frame = None
        self.view.itemconfigure(self.image_item, image="")
        self.view.itemconfigure(self.placeholder, state="normal")
        self.snapshot.configure(state="disabled")
        for var in self.action_vars.values():
            var.set("0")
        self.metrics.set("Кадры: 0\nТреки: 0\nFPS: —")
        self.stop_event = threading.Event()
        self.pause_event.clear()
        for widget in (*self.source_buttons, *self.option_widgets, self.run, self.dest):
            widget.configure(state="disabled")
        self.backend_box.configure(state="disabled")
        self.end.configure(state="normal")
        self.pause.configure(state="normal")
        self.progress.configure(maximum=1, value=0)
        self.status.set("Открываем источник…")
        self.output.set(str(self.folder))
        options = Options(
            **{key: var.get() for key, var in self.flags.items()},
            backend=self.backend.get(),
            gpu_python=self.gpu_python,
            trt_dir=self.trt_dir,
            telegram=self.telegram_settings,
        )
        threading.Thread(
            target=process_session,
            args=(
                self.source,
                self.folder,
                options,
                self.stop_event,
                self.pause_event,
                self.preview,
                self.result,
                self.events,
            ),
        ).start()

    def toggle_pause(self):
        if not self.stop_event or self.stop_event.is_set():
            return
        if self.pause_event.is_set():
            self.pause_event.clear()
            self.pause.configure(text="Пауза")
            self.status.set("Продолжаем анализ")
        else:
            self.pause_event.set()
            self.pause.configure(text="Продолжить")
            self.status.set("На паузе")

    def stop(self):
        if self.stop_event:
            self.stop_event.set()
            self.pause_event.clear()
            self.end.configure(state="disabled")
            self.pause.configure(state="disabled")
            self.status.set("Сохраняем результаты…")

    def close(self):
        if self.stop_event:
            self.closing = True
            self.stop()
        else:
            self.root.destroy()

    def poll(self):
        follow = self.log.yview()[1] >= 0.99
        for _ in range(200):
            try:
                entry = self.events.get_nowait()
            except queue.Empty:
                break
            self.entries.append(entry)
            if self.filter.get() in ("Все события", entry[2]):
                self.log.insert("", "end", values=entry)
        self.entries = self.entries[-JOURNAL_ROWS:]
        rows = self.log.get_children()
        if len(rows) > JOURNAL_ROWS:
            self.log.delete(*rows[:-JOURNAL_ROWS])
        if follow and self.log.winfo_viewable():
            self.log.yview_moveto(1)
        try:
            data = self.preview.get_nowait()
        except queue.Empty:
            pass
        else:
            self.frame = data["frame"]
            self.render()
            self.snapshot.configure(state="normal")
            for action, var in self.action_vars.items():
                var.set(str(data["current"].get(action, 0)))
            seconds = int(data["seconds"])
            self.metrics.set(f"Кадры: {data['processed']}\nТреки: {data['people']}\nFPS: {data['fps']:.1f}")
            if data["total"]:
                self.progress.configure(maximum=data["total"], value=data["processed"])
            if self.stop_event and not self.stop_event.is_set() and not self.pause_event.is_set():
                self.status.set(f"{seconds // 60:02}:{seconds % 60:02} · {data['detail']}")
        if not self.result.empty():
            ok, path, error = self.result.get_nowait()
            self.stop_event = None
            self.pause_event.clear()
            self.pause.configure(text="Пауза", state="disabled")
            self.end.configure(state="disabled")
            for widget in (*self.source_buttons, *self.option_widgets, self.run, self.dest):
                widget.configure(state="normal")
            self.backend_box.configure(state="readonly")
            self.status.set("Анализ завершён" if ok else "Ошибка анализа")
            self.output.set(path)
            if self.closing:
                self.root.destroy()
                return
            if not ok:
                messagebox.showerror("ChronoPose", error)
        self.root.after(20 if self.stop_event else 100, self.poll)


def main():
    user = ctypes.windll.user32
    try:
        user.SetProcessDpiAwarenessContext(-4)
    except AttributeError:
        user.SetProcessDPIAware()
    root = tk.Tk()
    App(root)
    root.update()
    user.SetWindowDisplayAffinity(user.GetParent(root.winfo_id()), 0x11)
    root.mainloop()


if __name__ == "__main__":
    main()
