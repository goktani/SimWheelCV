from __future__ import annotations

import tkinter as tk
import time
from collections import deque
from pathlib import Path
from threading import Event, Lock, Thread
from tkinter import messagebox, ttk

import cv2
from PIL import Image, ImageTk

from handwheel.controls import ControlFrame, DriveState, GestureStabilizer
from handwheel.outputs.vjoy import VJoyDevice, VJoyError, VJoyStatus
from handwheel.tracking import HandTracker


COLORS = {
    "background": "#0b1018",
    "panel": "#141b26",
    "panel_alt": "#192231",
    "border": "#273449",
    "text": "#eef4ff",
    "muted": "#8fa1b8",
    "cyan": "#36d6c7",
    "green": "#56d98b",
    "amber": "#ffbf5b",
    "red": "#ff6474",
}


class CameraCapture:
    """Continuously keeps only the newest webcam frame."""

    def __init__(self, index: int = 0) -> None:
        self.index = index
        self.capture: cv2.VideoCapture | None = None
        self.frame = None
        self.lock = Lock()
        self.stop_event = Event()
        self.thread: Thread | None = None
        self.frame_times: deque[float] = deque(maxlen=30)

    def start(self) -> bool:
        capture = cv2.VideoCapture(self.index, cv2.CAP_DSHOW)
        if not capture.isOpened():
            capture.release()
            capture = cv2.VideoCapture(self.index)
        if not capture.isOpened():
            capture.release()
            return False

        capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        capture.set(cv2.CAP_PROP_FPS, 30)
        capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self.capture = capture
        self.stop_event.clear()
        self.thread = Thread(target=self._capture_loop, name="handwheel-camera", daemon=True)
        self.thread.start()
        return True

    def _capture_loop(self) -> None:
        assert self.capture is not None
        while not self.stop_event.is_set():
            ok, frame = self.capture.read()
            if not ok:
                time.sleep(0.02)
                continue
            now = time.perf_counter()
            with self.lock:
                self.frame = frame
                self.frame_times.append(now)

    def latest(self):
        with self.lock:
            frame = None if self.frame is None else self.frame.copy()
            if len(self.frame_times) < 2:
                fps = 0.0
            else:
                elapsed = self.frame_times[-1] - self.frame_times[0]
                fps = (len(self.frame_times) - 1) / elapsed if elapsed > 0 else 0.0
        return frame, fps

    def stop(self) -> None:
        self.stop_event.set()
        if self.capture is not None:
            self.capture.release()
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(timeout=1.0)
        self.capture = None
        self.thread = None
        with self.lock:
            self.frame = None
            self.frame_times.clear()


class Gauge(tk.Canvas):
    def __init__(self, parent: tk.Misc, title: str, color: str, centered: bool = False) -> None:
        super().__init__(
            parent,
            width=230,
            height=82,
            background=COLORS["panel_alt"],
            highlightthickness=0,
        )
        self.title = title
        self.color = color
        self.centered = centered
        self.value = 0.0
        self.bind("<Configure>", lambda _event: self.redraw())

    def set_value(self, value: float) -> None:
        self.value = value
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        width = max(self.winfo_width(), 230)
        self.create_text(12, 14, anchor="w", text=self.title, fill=COLORS["muted"], font=("Segoe UI", 9, "bold"))
        self.create_text(
            width - 12,
            14,
            anchor="e",
            text=f"{self.value:+.2f}" if self.centered else f"{self.value:.2f}",
            fill=COLORS["text"],
            font=("Segoe UI", 10, "bold"),
        )
        left, right, top, bottom = 12, width - 12, 42, 58
        self.create_rectangle(left, top, right, bottom, fill=COLORS["background"], outline="")
        if self.centered:
            center = (left + right) / 2
            target = center + self.value * (right - left) / 2
            self.create_rectangle(min(center, target), top, max(center, target), bottom, fill=self.color, outline="")
            self.create_line(center, top - 4, center, bottom + 4, fill=COLORS["text"], width=2)
        else:
            target = left + self.value * (right - left)
            self.create_rectangle(left, top, target, bottom, fill=self.color, outline="")


class HandWheelApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("HandWheel")
        self.geometry("1120x720")
        self.minsize(980, 640)
        self.configure(background=COLORS["background"])

        self.device: VJoyDevice | None = None
        self.steering = tk.DoubleVar(value=0.0)
        self.throttle = tk.DoubleVar(value=0.0)
        self.brake = tk.DoubleVar(value=0.0)
        self.connection_text = tk.StringVar(value="Kontrol ediliyor")
        self.connection_color = COLORS["amber"]
        self.drive_state = tk.StringVar(value="COAST")
        self.camera: CameraCapture | None = None
        self.camera_image: ImageTk.PhotoImage | None = None
        self.camera_running = False
        self.hand_tracker: HandTracker | None = None
        self.gesture_stabilizer = GestureStabilizer(window_size=5)

        self._configure_styles()
        self._build_layout()
        self.protocol("WM_DELETE_WINDOW", self.close_app)
        self.after(100, self.refresh_status)
        self.after(300, self.start_camera)
        self.after(200, self.start_hand_tracking)

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TScale", background=COLORS["panel"], troughcolor=COLORS["background"])
        style.configure(
            "Accent.TButton",
            background=COLORS["cyan"],
            foreground="#071311",
            borderwidth=0,
            padding=(18, 10),
            font=("Segoe UI", 10, "bold"),
        )
        style.map("Accent.TButton", background=[("active", "#64e8dc"), ("disabled", COLORS["border"])])
        style.configure(
            "Secondary.TButton",
            background=COLORS["panel_alt"],
            foreground=COLORS["text"],
            borderwidth=1,
            padding=(16, 9),
            font=("Segoe UI", 9, "bold"),
        )

    def _panel(self, parent: tk.Misc) -> tk.Frame:
        return tk.Frame(parent, background=COLORS["panel"], highlightbackground=COLORS["border"], highlightthickness=1)

    def _build_layout(self) -> None:
        header = tk.Frame(self, background=COLORS["background"])
        header.pack(fill="x", padx=28, pady=(24, 18))
        tk.Label(header, text="HANDWHEEL", foreground=COLORS["text"], background=COLORS["background"], font=("Segoe UI", 24, "bold")).pack(side="left")
        tk.Label(header, text="WEBCAM DRIVING CONTROL", foreground=COLORS["cyan"], background=COLORS["background"], font=("Segoe UI", 9, "bold")).pack(side="left", padx=(14, 0), pady=(12, 0))

        self.status_badge = tk.Label(header, textvariable=self.connection_text, foreground=COLORS["background"], background=self.connection_color, font=("Segoe UI", 9, "bold"), padx=14, pady=7)
        self.status_badge.pack(side="right")

        content = tk.Frame(self, background=COLORS["background"])
        content.pack(fill="both", expand=True, padx=28, pady=(0, 24))
        content.grid_columnconfigure(0, weight=3)
        content.grid_columnconfigure(1, weight=2)
        content.grid_rowconfigure(0, weight=1)

        preview = self._panel(content)
        preview.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        self._build_preview(preview)

        sidebar = tk.Frame(content, background=COLORS["background"])
        sidebar.grid(row=0, column=1, sticky="nsew")
        sidebar.grid_columnconfigure(0, weight=1)
        self._build_controls(sidebar)

    def _build_preview(self, panel: tk.Frame) -> None:
        top = tk.Frame(panel, background=COLORS["panel"])
        top.pack(fill="x", padx=20, pady=(18, 12))
        tk.Label(top, text="KAMERA ONIZLEMESI", foreground=COLORS["text"], background=COLORS["panel"], font=("Segoe UI", 11, "bold")).pack(side="left")
        self.camera_status = tk.Label(top, text="BEKLEMEDE", foreground=COLORS["amber"], background=COLORS["panel"], font=("Segoe UI", 8, "bold"))
        self.camera_status.pack(side="right")

        self.camera_canvas = tk.Canvas(panel, background="#080c12", highlightthickness=0)
        self.camera_canvas.pack(fill="both", expand=True, padx=20, pady=(0, 16))

        def draw_placeholder(_event: tk.Event | None = None) -> None:
            if self.camera_running:
                return
            self.camera_canvas.delete("all")
            width, height = self.camera_canvas.winfo_width(), self.camera_canvas.winfo_height()
            cx, cy = width / 2, height / 2 - 22
            self.camera_canvas.create_oval(cx - 36, cy - 36, cx + 36, cy + 36, outline=COLORS["border"], width=2)
            self.camera_canvas.create_oval(cx - 13, cy - 13, cx + 13, cy + 13, outline=COLORS["cyan"], width=3)
            self.camera_canvas.create_text(cx, cy + 70, text="Kamera baslatiliyor", fill=COLORS["muted"], font=("Segoe UI", 11))
            self.camera_canvas.create_text(cx, cy + 96, text="Kamera kullanilamiyorsa baska uygulamalari kapat", fill=COLORS["text"], font=("Segoe UI", 9))

        self.camera_canvas.bind("<Configure>", draw_placeholder)

        footer = tk.Frame(panel, background=COLORS["panel"])
        footer.pack(fill="x", padx=20, pady=(0, 18))
        self.camera_info_labels: dict[str, tk.Label] = {}
        for title, value in (("EL TAKIBI", "KAPALI"), ("KAMERA", "BEKLEMEDE"), ("CIHAZ", "vJoy 1")):
            block = tk.Frame(footer, background=COLORS["panel_alt"], padx=14, pady=10)
            block.pack(side="left", fill="x", expand=True, padx=(0, 8))
            tk.Label(block, text=title, foreground=COLORS["muted"], background=COLORS["panel_alt"], font=("Segoe UI", 7, "bold")).pack(anchor="w")
            value_label = tk.Label(block, text=value, foreground=COLORS["text"], background=COLORS["panel_alt"], font=("Segoe UI", 10, "bold"))
            value_label.pack(anchor="w")
            self.camera_info_labels[title] = value_label

    def _build_controls(self, parent: tk.Frame) -> None:
        state_panel = self._panel(parent)
        state_panel.pack(fill="x", pady=(0, 14))
        tk.Label(state_panel, text="AKTIF DURUM", foreground=COLORS["muted"], background=COLORS["panel"], font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=18, pady=(16, 2))
        self.state_label = tk.Label(state_panel, textvariable=self.drive_state, foreground=COLORS["green"], background=COLORS["panel"], font=("Segoe UI", 25, "bold"))
        self.state_label.pack(anchor="w", padx=18, pady=(0, 14))

        control_panel = self._panel(parent)
        control_panel.pack(fill="both", expand=True, pady=(0, 14))
        tk.Label(control_panel, text="MANUEL KONTROL TESTI", foreground=COLORS["text"], background=COLORS["panel"], font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=18, pady=(16, 2))
        tk.Label(control_panel, text="Degerler dogrudan vJoy eksenlerine yazilir.", foreground=COLORS["muted"], background=COLORS["panel"], font=("Segoe UI", 8)).pack(anchor="w", padx=18, pady=(0, 12))

        self.steering_gauge = Gauge(control_panel, "DIREKSIYON / X", COLORS["cyan"], centered=True)
        self.steering_gauge.pack(fill="x", padx=18, pady=(0, 2))
        ttk.Scale(control_panel, from_=-1.0, to=1.0, variable=self.steering, command=self._controls_changed).pack(fill="x", padx=18, pady=(0, 12))

        self.throttle_gauge = Gauge(control_panel, "GAZ / Y", COLORS["green"])
        self.throttle_gauge.pack(fill="x", padx=18, pady=(0, 2))
        ttk.Scale(control_panel, from_=0.0, to=1.0, variable=self.throttle, command=self._controls_changed).pack(fill="x", padx=18, pady=(0, 12))

        self.brake_gauge = Gauge(control_panel, "FREN / Z", COLORS["red"])
        self.brake_gauge.pack(fill="x", padx=18, pady=(0, 2))
        ttk.Scale(control_panel, from_=0.0, to=1.0, variable=self.brake, command=self._controls_changed).pack(fill="x", padx=18, pady=(0, 16))

        actions = self._panel(parent)
        actions.pack(fill="x")
        self.connect_button = ttk.Button(actions, text="vJoy'a Baglan", style="Accent.TButton", command=self.toggle_connection)
        self.connect_button.pack(side="left", fill="x", expand=True, padx=(16, 6), pady=16)
        ttk.Button(actions, text="Notrle", style="Secondary.TButton", command=self.neutralize).pack(side="left", padx=(6, 16), pady=16)

        self._update_gauges(ControlFrame())

    def start_camera(self) -> None:
        if self.camera_running:
            return

        camera = CameraCapture()
        if not camera.start():
            self.camera_status.configure(text="KAMERA BULUNAMADI", foreground=COLORS["red"])
            self.camera_info_labels["KAMERA"].configure(text="HATA", foreground=COLORS["red"])
            self.camera_canvas.delete("all")
            self.camera_canvas.create_text(
                self.camera_canvas.winfo_width() / 2,
                self.camera_canvas.winfo_height() / 2,
                text="Webcam acilamadi\nWindows kamera iznini ve diger uygulamalari kontrol et",
                justify="center",
                fill=COLORS["red"],
                font=("Segoe UI", 11, "bold"),
            )
            return

        self.camera = camera
        self.camera_running = True
        self.camera_status.configure(text="CANLI", foreground=COLORS["green"])
        self.camera_info_labels["KAMERA"].configure(text="ACIK", foreground=COLORS["green"])
        self._update_camera_frame()

    def start_hand_tracking(self) -> None:
        model_path = Path(__file__).resolve().parents[2] / "models" / "hand_landmarker.task"
        try:
            self.hand_tracker = HandTracker(model_path)
            self.camera_info_labels["EL TAKIBI"].configure(text="ACIK", foreground=COLORS["green"])
        except (FileNotFoundError, RuntimeError) as exc:
            self.camera_info_labels["EL TAKIBI"].configure(text="HATA", foreground=COLORS["red"])
            messagebox.showerror("El Takibi Hatasi", str(exc))

    def _update_camera_frame(self) -> None:
        if not self.camera_running or self.camera is None:
            return

        frame, fps = self.camera.latest()
        if frame is None:
            self.after(15, self._update_camera_frame)
            return

        frame = cv2.flip(frame, 1)
        frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        if self.hand_tracker is not None:
            tracking, hands = self.hand_tracker.process(frame)
            self.hand_tracker.draw(frame, hands)
            self.camera_info_labels["EL TAKIBI"].configure(
                text=f"{tracking.hand_count}/2 EL",
                foreground=COLORS["green"] if tracking.hand_count == 2 else COLORS["amber"],
            )
            if tracking.steering is not None:
                self.steering.set(tracking.steering)
                stable_state = self.gesture_stabilizer.update(tracking.drive_state)
                throttle = 1.0 if stable_state == DriveState.THROTTLE else 0.0
                brake = 1.0 if stable_state == DriveState.BRAKE else 0.0
                self.throttle.set(throttle)
                self.brake.set(brake)
                preview_frame = ControlFrame(tracking.steering, throttle, brake)
                self._update_gauges(preview_frame)
                if self.device is not None:
                    try:
                        self.device.write(preview_frame)
                    except VJoyError as exc:
                        self.disconnect_vjoy()
                        messagebox.showerror("vJoy Yazma Hatasi", str(exc))
                cv2.putText(
                    frame,
                    f"STEERING {tracking.steering:+.2f}  ANGLE {tracking.angle_degrees:+.1f}",
                    (16, 60),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    (255, 191, 91),
                    2,
                    cv2.LINE_AA,
                )
                gesture_text = " / ".join(tracking.gestures)
                cv2.putText(
                    frame,
                    f"GESTURE {gesture_text}  STATE {stable_state.name}",
                    (16, 88),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    (86, 217, 139) if stable_state != DriveState.BRAKE else (255, 100, 116),
                    2,
                    cv2.LINE_AA,
                )
            else:
                self.gesture_stabilizer.reset()
                safe_frame = ControlFrame()
                self.steering.set(0.0)
                self.throttle.set(0.0)
                self.brake.set(0.0)
                self._update_gauges(safe_frame)
                if self.device is not None:
                    try:
                        self.device.write(safe_frame)
                    except VJoyError as exc:
                        self.disconnect_vjoy()
                        messagebox.showerror("vJoy Yazma Hatasi", str(exc))
        canvas_width = max(self.camera_canvas.winfo_width(), 1)
        canvas_height = max(self.camera_canvas.winfo_height(), 1)
        frame_height, frame_width = frame.shape[:2]
        scale = min(canvas_width / frame_width, canvas_height / frame_height)
        target_size = (max(1, int(frame_width * scale)), max(1, int(frame_height * scale)))
        frame = cv2.resize(frame, target_size, interpolation=cv2.INTER_AREA)

        cv2.putText(frame, f"{fps:.0f} FPS", (16, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (54, 214, 199), 2, cv2.LINE_AA)

        self.camera_image = ImageTk.PhotoImage(Image.fromarray(frame))
        self.camera_canvas.delete("all")
        self.camera_canvas.create_image(canvas_width / 2, canvas_height / 2, image=self.camera_image, anchor="center")
        self.after(15, self._update_camera_frame)

    def stop_camera(self) -> None:
        self.camera_running = False
        if self.camera is not None:
            self.camera.stop()
            self.camera = None
        self.camera_image = None

    def refresh_status(self) -> None:
        if self.device is not None:
            return
        try:
            status = VJoyDevice().status()
            if status == VJoyStatus.FREE:
                self._set_connection_status("vJoy hazir", COLORS["green"])
            elif status == VJoyStatus.OWN:
                self._set_connection_status("vJoy bagli", COLORS["cyan"])
            else:
                self._set_connection_status(f"vJoy {status.name.lower()}", COLORS["red"])
        except VJoyError as exc:
            self._set_connection_status("vJoy hatasi", COLORS["red"])
            messagebox.showerror("vJoy Hatasi", str(exc))

    def _set_connection_status(self, text: str, color: str) -> None:
        self.connection_text.set(text)
        self.connection_color = color
        self.status_badge.configure(background=color)

    def toggle_connection(self) -> None:
        if self.device is not None:
            self.disconnect_vjoy()
            return
        try:
            device = VJoyDevice()
            device.open()
            self.device = device
            self.connect_button.configure(text="Baglantiyi Kes")
            self._set_connection_status("vJoy bagli", COLORS["cyan"])
            self._write_current_frame()
        except VJoyError as exc:
            messagebox.showerror("Baglanti Hatasi", str(exc))
            self._set_connection_status("Baglanti basarisiz", COLORS["red"])

    def disconnect_vjoy(self) -> None:
        if self.device is not None:
            self.device.close()
            self.device = None
        self.connect_button.configure(text="vJoy'a Baglan")
        self._set_connection_status("vJoy hazir", COLORS["green"])

    def _controls_changed(self, _value: str | None = None) -> None:
        frame = self._current_frame()
        self._update_gauges(frame)
        if self.device is not None:
            try:
                self.device.write(frame)
            except VJoyError as exc:
                self.disconnect_vjoy()
                messagebox.showerror("vJoy Yazma Hatasi", str(exc))

    def _current_frame(self) -> ControlFrame:
        return ControlFrame(self.steering.get(), self.throttle.get(), self.brake.get())

    def _write_current_frame(self) -> None:
        if self.device is not None:
            self.device.write(self._current_frame())

    def _update_gauges(self, frame: ControlFrame) -> None:
        self.steering_gauge.set_value(frame.steering)
        self.throttle_gauge.set_value(frame.throttle)
        self.brake_gauge.set_value(frame.brake)
        self.drive_state.set(frame.drive_state.name)
        state_colors = {
            DriveState.COAST: COLORS["green"],
            DriveState.THROTTLE: COLORS["amber"],
            DriveState.BRAKE: COLORS["red"],
        }
        self.state_label.configure(foreground=state_colors[frame.drive_state])

    def neutralize(self) -> None:
        self.steering.set(0.0)
        self.throttle.set(0.0)
        self.brake.set(0.0)
        self._controls_changed()

    def close_app(self) -> None:
        self.stop_camera()
        if self.hand_tracker is not None:
            self.hand_tracker.close()
            self.hand_tracker = None
        self.disconnect_vjoy()
        self.destroy()


def main() -> int:
    app = HandWheelApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
