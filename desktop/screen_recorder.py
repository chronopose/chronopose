"""ChronoPose portable screen recorder for Windows."""
import csv
import ctypes
import queue

# The portable launcher uses Python isolated mode.
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import cv2
import numpy as np
from PIL import Image, ImageGrab, ImageTk

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pose_overlay import Detector

VIDEO_FPS = 60
JOURNAL_ROWS = 1000


def record(area, folder, stop, preview, result, events):
    writer = None
    try:
        detector = Detector()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / datetime.now().strftime("ChronoPose_%Y-%m-%d_%H-%M-%S_%f.mp4")
        temp = path.with_suffix(".partial.mp4")
        journal_path = path.with_suffix(".csv")
        width, height = area[2]-area[0], area[3]-area[1]
        writer = cv2.VideoWriter(str(temp), cv2.CAP_FFMPEG,
                                 cv2.VideoWriter_fourcc(*"mp4v"), VIDEO_FPS, (width, height))
        if not writer.isOpened():
            raise OSError("Не удалось открыть файл видео для записи.")

        with journal_path.open("w", newline="", encoding="utf-8-sig") as journal:
            csv_log = csv.writer(journal, delimiter=";")
            csv_log.writerow(("Время", "Секунда видео", "Человек", "Событие"))

            def log(at, person, action):
                wall_time = datetime.now().isoformat(sep=" ", timespec="milliseconds")
                csv_log.writerow((wall_time, f"{at:.3f}", person, action))
                journal.flush()
                events.put((f"{at:.2f}", person, action))

            start = time.monotonic()
            log(0, "", "Начало записи")
            previous = None
            processed = 0
            written = 0
            active = {}
            elapsed = 0
            while previous is None or not stop.is_set():
                rgb = ImageGrab.grab(bbox=area, all_screens=True)
                captured = time.monotonic() - start
                frame = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)
                detail = detector.annotate(frame)
                for person in active.keys() - detector.tracks.keys():
                    log(captured, person, "Вышел из кадра")
                    del active[person]
                for person, action in detector.observations.items():
                    if active.get(person) != action:
                        log(captured, person, action)
                        active[person] = action

                # Keep the MP4 on wall-clock time without pacing capture or inference.
                target = round(captured * VIDEO_FPS)
                while written < target:
                    writer.write(frame if previous is None else previous)
                    written += 1
                previous = frame
                processed += 1
                elapsed = time.monotonic() - start
                fps = processed / max(elapsed, .001)
                if preview.full():
                    try:
                        preview.get_nowait()
                    except queue.Empty:
                        pass
                preview.put_nowait((frame, detail, int(elapsed), fps))

            target = max(written + 1, round(elapsed * VIDEO_FPS))
            while written < target:
                writer.write(previous)
                written += 1
            log(elapsed, "", "Конец записи")

        writer.release()
        writer = None
        cap = cv2.VideoCapture(str(temp))
        try:
            if not cap.isOpened() or not cap.read()[0]:
                raise OSError("Не удалось проверить сохранённую запись.")
        finally:
            cap.release()
        temp.rename(path)
        result.put((True, str(path)))
    except Exception as exc:
        result.put((False, str(exc)))
    finally:
        if writer is not None:
            writer.release()


class App:
    def __init__(self, root):
        self.root = root
        root.title("ChronoPose · Запись экрана")
        root.geometry("740x575")
        root.minsize(630, 510)
        root.configure(bg="#12212e")
        self.area = None
        self.stop_event = None
        self.closing = False
        self.folder = Path.home() / "Videos" / "ChronoPose"
        self.preview = queue.Queue(1)
        self.result = queue.Queue()
        self.title = tk.Label(root, text="Захват экрана", font=("Segoe UI", 21, "bold"), bg="#12212e", fg="white")
        self.title.pack(anchor="w", padx=20, pady=(16, 5))
        self.status = tk.StringVar(value="Выберите участок экрана, на котором видно человека.")
        tk.Label(root, textvariable=self.status, bg="#12212e", fg="#bcd4df",
                 font=("Segoe UI", 11)).pack(anchor="w", padx=20)
        self.events = queue.SimpleQueue()
        self.frame = None
        self.view = tk.Canvas(root, bg="#09141e", highlightthickness=0)
        self.view.pack(fill="both", expand=True, padx=20, pady=12)
        self.image_item = self.view.create_image(0, 0, anchor="nw")
        self.view.bind("<Configure>", lambda event: self.render())
        bar = ttk.Frame(root)
        bar.pack(fill="x", padx=20)
        self.select = ttk.Button(bar, text="Выбрать область", command=self.choose)
        self.select.pack(side="left", padx=3, ipady=5)
        self.run = ttk.Button(bar, text="Запустить", command=self.start, state="disabled")
        self.run.pack(side="left", padx=3, ipady=5)
        self.end = ttk.Button(bar, text="Остановить", command=self.stop, state="disabled")
        self.end.pack(side="left", padx=3, ipady=5)
        self.dest = ttk.Button(bar, text="Папка сохранения…", command=self.pick_folder)
        self.dest.pack(side="right", padx=3, ipady=5)
        self.output = tk.StringVar(value=str(self.folder))
        tk.Label(root, textvariable=self.output, anchor="w", bg="#12212e", fg="#c1d5e0",
                 wraplength=680).pack(anchor="w", padx=20, pady=10)
        self.journal_toggle = ttk.Button(root, text="Показать журнал", command=self.toggle_journal)
        self.journal_toggle.pack(anchor="w", padx=20, pady=(0, 8))
        self.journal = ttk.Frame(root)
        columns = ("time", "person", "action")
        self.log = ttk.Treeview(self.journal, columns=columns, show="headings", height=7)
        for column, title, width in zip(columns, ("Секунда", "Человек", "Событие"), (85, 85, 320)):
            self.log.heading(column, text=title)
            self.log.column(column, width=width, stretch=column == "action")
        scroll = ttk.Scrollbar(self.journal, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(8, self.poll)

    def toggle_journal(self):
        if self.journal.winfo_manager():
            self.journal.pack_forget()
            self.journal_toggle.configure(text="Показать журнал")
        else:
            self.journal.pack(fill="x", padx=20, pady=(0, 12))
            self.journal_toggle.configure(text="Свернуть журнал")
            self.log.yview_moveto(1)

    def render(self):
        if self.frame is None:
            return
        size = (self.view.winfo_width(), self.view.winfo_height())
        if min(size) < 2:
            return
        rgb = cv2.cvtColor(cv2.resize(self.frame, size), cv2.COLOR_BGR2RGB)
        self.photo = ImageTk.PhotoImage(Image.fromarray(rgb))
        self.view.itemconfigure(self.image_item, image=self.photo)

    def pick_folder(self):
        path = filedialog.askdirectory(title="Куда сохранять записи?")
        if path:
            self.folder = Path(path)
            self.output.set(path)

    def choose(self):
        self.root.withdraw()
        self.root.after(180, self.overlay)

    def overlay(self):
        user = ctypes.windll.user32
        x, y, w, h = [user.GetSystemMetrics(k) for k in (76, 77, 78, 79)]
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.attributes("-alpha", .38)
        win.geometry(f"{w}x{h}+0+0")
        canvas = tk.Canvas(win, cursor="crosshair", bg="#07121f", highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        canvas.create_text(w//2, 55, text="Обведите область мышью   ·   Esc — отмена",
                           fill="white", font=("Segoe UI", 20, "bold"))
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
                canvas.create_rectangle(point[0]-x, point[1]-y, e.x_root-x, e.y_root-y,
                                        outline="white", width=4, tags="selection")

        def up(e):
            if not point:
                return
            left, r = sorted((point[0], e.x_root))
            t, b = sorted((point[1], e.y_root))
            r -= (r-left) % 2
            b -= (b-t) % 2
            if r-left >= 16 and b-t >= 16:
                self.area = (left, t, r, b)
                self.run.configure(state="normal")
                self.status.set(f"Область {r-left} × {b-t} пикс.   ·   Готово к записи")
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
        if self.stop_event or not self.area:
            return
        self.log.delete(*self.log.get_children())
        self.stop_event = threading.Event()
        for button in (self.select, self.run, self.dest):
            button.configure(state="disabled")
        self.end.configure(state="normal")
        self.status.set("Запускается запись…")
        self.output.set(str(self.folder))
        threading.Thread(target=record, args=(self.area, self.folder, self.stop_event,
                                              self.preview, self.result, self.events)).start()

    def stop(self):
        if self.stop_event:
            self.stop_event.set()
            self.end.configure(state="disabled")
            self.status.set("Сохраняется видео…")

    def close(self):
        if self.stop_event:
            self.closing = True
            self.stop()
        else:
            self.root.destroy()

    def poll(self):
        follow = self.log.yview()[1] >= .99
        for _ in range(100):
            try:
                entry = self.events.get_nowait()
            except queue.Empty:
                break
            self.log.insert("", "end", values=entry)
        rows = self.log.get_children()
        if len(rows) > JOURNAL_ROWS:
            self.log.delete(*rows[:-JOURNAL_ROWS])
        if follow and self.log.winfo_viewable():
            self.log.yview_moveto(1)
        try:
            self.frame, detail, seconds, fps = self.preview.get_nowait()
        except queue.Empty:
            pass
        else:
            self.render()
            if self.stop_event and not self.stop_event.is_set():
                self.status.set(f"Запись {seconds//60:02}:{seconds%60:02} · {fps:.1f} FPS · {detail}")
        if not self.result.empty():
            ok, msg = self.result.get_nowait()
            self.stop_event = None
            self.end.configure(state="disabled")
            for button in (self.select, self.run, self.dest):
                button.configure(state="normal")
            self.status.set("Видео сохранено" if ok else "Запись прервана")
            if ok:
                self.output.set(msg)
            else:
                messagebox.showerror("ChronoPose", msg)
            if self.closing:
                self.root.destroy()
                return
        self.root.after(8 if self.stop_event else 100, self.poll)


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
