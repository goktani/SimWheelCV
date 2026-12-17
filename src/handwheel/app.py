from __future__ import annotations

from collections import deque
from pathlib import Path
from threading import Event, Lock, Thread
import time
import tkinter as tk
from tkinter import messagebox, ttk

import cv2
from PIL import Image, ImageTk

from handwheel.aruco_tracking import ArucoWheelTracker
from handwheel.controls import (
    ControlFrame,
    DRIVING_PROFILES,
    DriveState,
    GestureStabilizer,
    PedalRamp,
    SteeringConfig,
    SteeringProcessor,
)
from handwheel.head_tracking import HeadLookResult, HeadLookTracker
from handwheel.markers import generate_marker_sheet
from handwheel.outputs.vjoy import VJoyDevice, VJoyError, VJoyStatus
from handwheel.tracking import CAB_BUTTON_LABELS, CabGestureController, HandTracker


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

MODE_ARUCO = "aruco"
MODE_HAND = "hand"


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
            width=220,
            height=46,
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
        width = max(self.winfo_width(), 220)
        self.create_text(10, 11, anchor="w", text=self.title, fill=COLORS["muted"], font=("Segoe UI", 8, "bold"))
        self.create_text(
            width - 10,
            11,
            anchor="e",
            text=f"{self.value:+.2f}" if self.centered else f"{self.value:.2f}",
            fill=COLORS["text"],
            font=("Segoe UI", 9, "bold"),
        )
        left, right, top, bottom = 10, width - 10, 25, 37
        self.create_rectangle(left, top, right, bottom, fill=COLORS["background"], outline="")
        if self.centered:
            center = (left + right) / 2
            target = center + self.value * (right - left) / 2
            self.create_rectangle(min(center, target), top, max(center, target), bottom, fill=self.color, outline="")
            self.create_line(center, top - 2, center, bottom + 2, fill=COLORS["text"], width=2)
        else:
            target = left + self.value * (right - left)
            self.create_rectangle(left, top, target, bottom, fill=self.color, outline="")


class HandWheelApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("HandWheel — ETS 2 & Webcam Steering")
        self.geometry("1280x860")
        self.minsize(1100, 740)
        self.configure(background=COLORS["background"])

        default_profile = DRIVING_PROFILES["ets2"]

        self.device: VJoyDevice | None = None
        self.steering = tk.DoubleVar(value=0.0)
        self.throttle = tk.DoubleVar(value=0.0)
        self.brake = tk.DoubleVar(value=0.0)
        self.connection_text = tk.StringVar(value="Kontrol ediliyor")
        self.connection_color = COLORS["amber"]
        self.drive_state = tk.StringVar(value="COAST")

        # Mode, profile, and tuning parameters
        self.tracking_mode = tk.StringVar(value=MODE_ARUCO)
        self.profile_var = tk.StringVar(value=default_profile.key)
        self.max_angle_var = tk.DoubleVar(value=default_profile.max_angle)
        self.deadzone_var = tk.DoubleVar(value=default_profile.deadzone_degrees)
        self.smoothing_var = tk.DoubleVar(value=default_profile.smoothing)
        self.curve_var = tk.DoubleVar(value=default_profile.curve_exponent)
        self.pedal_markers_var = tk.BooleanVar(value=True)
        self.hybrid_gestures_var = tk.BooleanVar(value=False)
        self.head_look_var = tk.BooleanVar(value=False)

        self._saved_mode_angles: dict[str, float] = {
            MODE_ARUCO: default_profile.max_angle,
            MODE_HAND: 75.0,
        }

        self.camera: CameraCapture | None = None
        self.camera_image: ImageTk.PhotoImage | None = None
        self.camera_running = False
        self.hand_tracker: HandTracker | None = None
        self.head_tracker: HeadLookTracker | None = None
        self.aruco_tracker = ArucoWheelTracker(enable_pedal_markers=True)
        self.gesture_stabilizer = GestureStabilizer(window_size=5)
        self.cab_controller = CabGestureController()
        self.throttle_ramp = PedalRamp(ramp_up_seconds=default_profile.pedal_ramp_seconds)
        self.brake_ramp = PedalRamp(ramp_up_seconds=default_profile.pedal_ramp_seconds)
        self.steering_processor = SteeringProcessor(
            SteeringConfig(
                max_angle=default_profile.max_angle,
                deadzone_degrees=default_profile.deadzone_degrees,
                curve_exponent=default_profile.curve_exponent,
                smoothing=default_profile.smoothing,
            )
        )

        self._frame_counter = 0
        self._last_cab_hands: list[list[tuple[int, int]]] = []
        self._last_cab_buttons: tuple[bool, ...] = (False,) * len(CAB_BUTTON_LABELS)
        self._last_head_result = HeadLookResult(False, 0.0, None)

        self._configure_styles()
        self._build_layout()
        self.protocol("WM_DELETE_WINDOW", self.close_app)
        self.after(100, self.refresh_status)
        self.after(250, self.start_camera)

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TScale", background=COLORS["panel"], troughcolor=COLORS["background"])
        style.configure(
            "TRadiobutton",
            background=COLORS["panel"],
            foreground=COLORS["text"],
            font=("Segoe UI", 9, "bold"),
        )
        style.map("TRadiobutton", background=[("active", COLORS["panel"])])
        style.configure(
            "TCheckbutton",
            background=COLORS["panel"],
            foreground=COLORS["text"],
            font=("Segoe UI", 8.5),
        )
        style.map("TCheckbutton", background=[("active", COLORS["panel"])])
        style.configure(
            "Accent.TButton",
            background=COLORS["cyan"],
            foreground="#071311",
            borderwidth=0,
            padding=(14, 7),
            font=("Segoe UI", 9, "bold"),
        )
        style.map("Accent.TButton", background=[("active", "#64e8dc"), ("disabled", COLORS["border"])])
        style.configure(
            "Secondary.TButton",
            background=COLORS["panel_alt"],
            foreground=COLORS["text"],
            borderwidth=1,
            padding=(10, 6),
            font=("Segoe UI", 8.5, "bold"),
        )

    def _panel(self, parent: tk.Misc) -> tk.Frame:
        return tk.Frame(parent, background=COLORS["panel"], highlightbackground=COLORS["border"], highlightthickness=1)

    def _build_layout(self) -> None:
        header = tk.Frame(self, background=COLORS["background"])
        header.pack(fill="x", padx=22, pady=(14, 10))
        tk.Label(header, text="HANDWHEEL", foreground=COLORS["text"], background=COLORS["background"], font=("Segoe UI", 21, "bold")).pack(side="left")
        tk.Label(header, text="ETS 2 / ARUCO & HYBRID CONTROL", foreground=COLORS["cyan"], background=COLORS["background"], font=("Segoe UI", 9, "bold")).pack(side="left", padx=(12, 0), pady=(9, 0))

        self.status_badge = tk.Label(header, textvariable=self.connection_text, foreground=COLORS["background"], background=self.connection_color, font=("Segoe UI", 9, "bold"), padx=14, pady=5)
        self.status_badge.pack(side="right")

        content = tk.Frame(self, background=COLORS["background"])
        content.pack(fill="both", expand=True, padx=22, pady=(0, 16))
        content.grid_columnconfigure(0, weight=3)
        content.grid_columnconfigure(1, weight=2)
        content.grid_rowconfigure(0, weight=1)

        preview = self._panel(content)
        preview.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        self._build_preview(preview)

        sidebar = tk.Frame(content, background=COLORS["background"])
        sidebar.grid(row=0, column=1, sticky="nsew")
        sidebar.grid_columnconfigure(0, weight=1)
        self._build_controls(sidebar)

    def _build_preview(self, panel: tk.Frame) -> None:
        top = tk.Frame(panel, background=COLORS["panel"])
        top.pack(fill="x", padx=16, pady=(12, 8))
        tk.Label(top, text="KAMERA ONIZLEMESI", foreground=COLORS["text"], background=COLORS["panel"], font=("Segoe UI", 10, "bold")).pack(side="left")
        self.camera_status = tk.Label(top, text="BEKLEMEDE", foreground=COLORS["amber"], background=COLORS["panel"], font=("Segoe UI", 8, "bold"))
        self.camera_status.pack(side="right")

        self.camera_canvas = tk.Canvas(panel, background="#080c12", highlightthickness=0)
        self.camera_canvas.pack(fill="both", expand=True, padx=16, pady=(0, 10))

        def draw_placeholder(_event: tk.Event | None = None) -> None:
            if self.camera_running:
                return
            self.camera_canvas.delete("all")
            width, height = self.camera_canvas.winfo_width(), self.camera_canvas.winfo_height()
            cx, cy = width / 2, height / 2 - 20
            self.camera_canvas.create_oval(cx - 34, cy - 34, cx + 34, cy + 34, outline=COLORS["border"], width=2)
            self.camera_canvas.create_oval(cx - 12, cy - 12, cx + 12, cy + 12, outline=COLORS["cyan"], width=3)
            self.camera_canvas.create_text(cx, cy + 62, text="Kamera baslatiliyor", fill=COLORS["muted"], font=("Segoe UI", 11))
            self.camera_canvas.create_text(cx, cy + 86, text="Kamera kullanilamiyorsa baska uygulamalari kapat", fill=COLORS["text"], font=("Segoe UI", 9))

        self.camera_canvas.bind("<Configure>", draw_placeholder)

        footer = tk.Frame(panel, background=COLORS["panel"])
        footer.pack(fill="x", padx=16, pady=(0, 12))
        self.camera_info_labels: dict[str, tk.Label] = {}
        for title, value in (("TAKIP", "ARUCO"), ("KAMERA", "BEKLEMEDE"), ("CIHAZ", "vJoy 1")):
            block = tk.Frame(footer, background=COLORS["panel_alt"], padx=10, pady=7)
            block.pack(side="left", fill="x", expand=True, padx=(0, 8))
            tk.Label(block, text=title, foreground=COLORS["muted"], background=COLORS["panel_alt"], font=("Segoe UI", 7, "bold")).pack(anchor="w")
            value_label = tk.Label(block, text=value, foreground=COLORS["text"], background=COLORS["panel_alt"], font=("Segoe UI", 9.5, "bold"))
            value_label.pack(anchor="w")
            self.camera_info_labels[title] = value_label

    def _build_controls(self, parent: tk.Frame) -> None:
        # Mode & Driving Profile selector
        top_panel = self._panel(parent)
        top_panel.pack(fill="x", pady=(0, 8))

        state_row = tk.Frame(top_panel, background=COLORS["panel"])
        state_row.pack(fill="x", padx=14, pady=(8, 4))
        tk.Label(state_row, text="AKTIF DURUM", foreground=COLORS["muted"], background=COLORS["panel"], font=("Segoe UI", 8, "bold")).pack(side="left")
        self.state_label = tk.Label(state_row, textvariable=self.drive_state, foreground=COLORS["green"], background=COLORS["panel"], font=("Segoe UI", 15, "bold"))
        self.state_label.pack(side="right")

        mode_row = tk.Frame(top_panel, background=COLORS["panel"])
        mode_row.pack(fill="x", padx=14, pady=(0, 4))
        ttk.Radiobutton(
            mode_row,
            text="Kopuk Direksiyon (ArUco)",
            value=MODE_ARUCO,
            variable=self.tracking_mode,
            command=self._on_mode_changed,
        ).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(
            mode_row,
            text="El Takibi (MediaPipe)",
            value=MODE_HAND,
            variable=self.tracking_mode,
            command=self._on_mode_changed,
        ).pack(side="left")

        profile_row = tk.Frame(top_panel, background=COLORS["panel"])
        profile_row.pack(fill="x", padx=14, pady=(2, 8))
        tk.Label(profile_row, text="PROFIL:", foreground=COLORS["muted"], background=COLORS["panel"], font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 8))
        for key, profile in DRIVING_PROFILES.items():
            ttk.Radiobutton(
                profile_row,
                text=profile.label,
                value=key,
                variable=self.profile_var,
                command=lambda k=key: self.apply_profile(k),
            ).pack(side="left", padx=(0, 10))

        # Steering & ETS 2 features panel
        tune_panel = self._panel(parent)
        tune_panel.pack(fill="x", pady=(0, 8))
        tk.Label(tune_panel, text="DIREKSIYON & ETS 2 AYARLARI", foreground=COLORS["text"], background=COLORS["panel"], font=("Segoe UI", 9.5, "bold")).pack(anchor="w", padx=14, pady=(8, 4))

        self.max_angle_label = self._add_tuning_slider(
            tune_panel,
            "Donus Araligi",
            self.max_angle_var,
            90.0,
            450.0,
            lambda v: f"+-{v:.0f} deg",
        )
        self.deadzone_label = self._add_tuning_slider(
            tune_panel,
            "Olu Bolge",
            self.deadzone_var,
            0.0,
            15.0,
            lambda v: f"{v:.1f} deg",
        )
        self.smoothing_label = self._add_tuning_slider(
            tune_panel,
            "Yumusatma",
            self.smoothing_var,
            0.0,
            0.85,
            lambda v: f"{v:.2f}",
        )
        self.curve_label = self._add_tuning_slider(
            tune_panel,
            "Hassasiyet Egrisi",
            self.curve_var,
            1.0,
            2.2,
            lambda v: f"{v:.2f}",
        )

        self.pedal_check = ttk.Checkbutton(
            tune_panel,
            text="Gaz/Fren Etiketleri (ID 1=Fren, ID 2=Gaz)",
            variable=self.pedal_markers_var,
            command=self._on_tuning_changed,
        )
        self.pedal_check.pack(anchor="w", padx=14, pady=(2, 1))

        self.hybrid_check = ttk.Checkbutton(
            tune_panel,
            text="Hibrit El Jestleri (CC / Korna / Sinyal / Silecek)",
            variable=self.hybrid_gestures_var,
            command=self._on_hybrid_toggled,
        )
        self.hybrid_check.pack(anchor="w", padx=14, pady=(1, 1))

        self.head_check = ttk.Checkbutton(
            tune_panel,
            text="Kafa Takibi (Sag/Sol Bakis -> vJoy RX)",
            variable=self.head_look_var,
            command=self._on_head_toggled,
        )
        self.head_check.pack(anchor="w", padx=14, pady=(1, 6))

        util_row = tk.Frame(tune_panel, background=COLORS["panel"])
        util_row.pack(fill="x", padx=14, pady=(0, 10))
        ttk.Button(util_row, text="Merkezi Sifirla", style="Secondary.TButton", command=self.calibrate_center).pack(side="left", fill="x", expand=True, padx=(0, 5))
        ttk.Button(util_row, text="A4 Etiket Sablonu", style="Secondary.TButton", command=self.create_marker_sheet).pack(side="left", fill="x", expand=True, padx=(5, 0))

        # Live gauges + cab buttons
        control_panel = self._panel(parent)
        control_panel.pack(fill="both", expand=True, pady=(0, 8))
        tk.Label(control_panel, text="CANLI CIKIS / MANUEL TEST", foreground=COLORS["text"], background=COLORS["panel"], font=("Segoe UI", 9.5, "bold")).pack(anchor="w", padx=14, pady=(8, 4))

        self.steering_gauge = Gauge(control_panel, "DIREKSIYON / X", COLORS["cyan"], centered=True)
        self.steering_gauge.pack(fill="x", padx=14, pady=(0, 2))
        ttk.Scale(control_panel, from_=-1.0, to=1.0, variable=self.steering, command=self._controls_changed).pack(fill="x", padx=14, pady=(0, 4))

        self.throttle_gauge = Gauge(control_panel, "GAZ / Y", COLORS["green"])
        self.throttle_gauge.pack(fill="x", padx=14, pady=(0, 2))
        ttk.Scale(control_panel, from_=0.0, to=1.0, variable=self.throttle, command=self._controls_changed).pack(fill="x", padx=14, pady=(0, 4))

        self.brake_gauge = Gauge(control_panel, "FREN / Z", COLORS["red"])
        self.brake_gauge.pack(fill="x", padx=14, pady=(0, 2))
        ttk.Scale(control_panel, from_=0.0, to=1.0, variable=self.brake, command=self._controls_changed).pack(fill="x", padx=14, pady=(0, 4))

        self.look_gauge = Gauge(control_panel, "KAFA BAKIS / RX", COLORS["amber"], centered=True)
        self.look_gauge.pack(fill="x", padx=14, pady=(0, 6))

        btn_row = tk.Frame(control_panel, background=COLORS["panel"])
        btn_row.pack(fill="x", padx=14, pady=(0, 8))
        self.cab_button_pills: list[tk.Label] = []
        for idx, label in enumerate(CAB_BUTTON_LABELS):
            pill = tk.Label(
                btn_row,
                text=f"B{idx + 1}:{label}",
                foreground=COLORS["muted"],
                background=COLORS["panel_alt"],
                font=("Segoe UI", 7.5, "bold"),
                padx=6,
                pady=3,
            )
            pill.pack(side="left", fill="x", expand=True, padx=(0 if idx == 0 else 4, 0))
            self.cab_button_pills.append(pill)

        # Connection actions
        actions = self._panel(parent)
        actions.pack(fill="x")
        self.connect_button = ttk.Button(actions, text="vJoy'a Baglan", style="Accent.TButton", command=self.toggle_connection)
        self.connect_button.pack(side="left", fill="x", expand=True, padx=(12, 6), pady=10)
        ttk.Button(actions, text="Notrle", style="Secondary.TButton", command=self.neutralize).pack(side="left", padx=(6, 12), pady=10)

        self._update_gauges(ControlFrame())

    def _add_tuning_slider(
        self,
        parent: tk.Frame,
        title: str,
        variable: tk.DoubleVar,
        minimum: float,
        maximum: float,
        formatter,
    ) -> tk.Label:
        row = tk.Frame(parent, background=COLORS["panel"])
        row.pack(fill="x", padx=14, pady=(0, 1))
        tk.Label(row, text=title, foreground=COLORS["muted"], background=COLORS["panel"], font=("Segoe UI", 8, "bold")).pack(side="left")
        val_label = tk.Label(row, text=formatter(variable.get()), foreground=COLORS["text"], background=COLORS["panel"], font=("Segoe UI", 8, "bold"))
        val_label.pack(side="right")

        def on_slide(_raw: str) -> None:
            val_label.configure(text=formatter(variable.get()))
            self._on_tuning_changed()

        scale = ttk.Scale(parent, from_=minimum, to=maximum, variable=variable, command=on_slide)
        scale.pack(fill="x", padx=14, pady=(0, 3))
        if variable is self.max_angle_var:
            self.max_angle_scale = scale
        return val_label

    def apply_profile(self, profile_key: str) -> None:
        profile = DRIVING_PROFILES.get(profile_key)
        if profile is None:
            return
        if self.tracking_mode.get() == MODE_ARUCO:
            self.max_angle_var.set(profile.max_angle)
            self.max_angle_label.configure(text=f"+-{profile.max_angle:.0f} deg")
        self.deadzone_var.set(profile.deadzone_degrees)
        self.deadzone_label.configure(text=f"{profile.deadzone_degrees:.1f} deg")
        self.smoothing_var.set(profile.smoothing)
        self.smoothing_label.configure(text=f"{profile.smoothing:.2f}")
        self.curve_var.set(profile.curve_exponent)
        self.curve_label.configure(text=f"{profile.curve_exponent:.2f}")
        self.throttle_ramp.ramp_up_seconds = profile.pedal_ramp_seconds
        self.brake_ramp.ramp_up_seconds = profile.pedal_ramp_seconds
        self._on_tuning_changed()

    def _on_tuning_changed(self) -> None:
        mode = self.tracking_mode.get()
        max_angle = self.max_angle_var.get()
        self._saved_mode_angles[mode] = max_angle
        deadzone = min(self.deadzone_var.get(), max(0.0, max_angle - 1.0))
        self.steering_processor.config.max_angle = max_angle
        self.steering_processor.config.deadzone_degrees = deadzone
        self.steering_processor.config.smoothing = self.smoothing_var.get()
        self.steering_processor.config.curve_exponent = self.curve_var.get()
        self.aruco_tracker.enable_pedal_markers = self.pedal_markers_var.get()

    def _on_mode_changed(self) -> None:
        mode = self.tracking_mode.get()
        self.gesture_stabilizer.reset()
        self.steering_processor.reset(clear_offset=True)
        self.aruco_tracker.reset()
        self.cab_controller.reset()
        self.throttle_ramp.reset()
        self.brake_ramp.reset()

        if mode == MODE_ARUCO:
            self.max_angle_scale.configure(from_=90.0, to=450.0)
            self.max_angle_var.set(self._saved_mode_angles.get(MODE_ARUCO, 360.0))
            self.pedal_check.state(["!disabled"])
            self.hybrid_check.state(["!disabled"])
            self.camera_info_labels["TAKIP"].configure(text="ARUCO", foreground=COLORS["cyan"])
        else:
            self.max_angle_scale.configure(from_=45.0, to=120.0)
            self.max_angle_var.set(self._saved_mode_angles.get(MODE_HAND, 75.0))
            self.pedal_check.state(["disabled"])
            self.hybrid_check.state(["disabled"])
            self._ensure_hand_tracker()

        self.max_angle_label.configure(text=f"+-{self.max_angle_var.get():.0f} deg")
        self._on_tuning_changed()

    def _on_hybrid_toggled(self) -> None:
        self.cab_controller.reset()
        self._last_cab_hands = []
        self._last_cab_buttons = (False,) * len(CAB_BUTTON_LABELS)
        if self.hybrid_gestures_var.get():
            if not self._ensure_hand_tracker():
                self.hybrid_gestures_var.set(False)

    def _on_head_toggled(self) -> None:
        self._last_head_result = HeadLookResult(False, 0.0, None)
        if self.head_look_var.get():
            if self.head_tracker is None:
                try:
                    self.head_tracker = HeadLookTracker()
                except FileNotFoundError as exc:
                    messagebox.showerror("Kafa Takibi Hatasi", str(exc))
                    self.head_look_var.set(False)
        elif self.head_tracker is not None:
            self.head_tracker.reset()

    def _ensure_hand_tracker(self) -> bool:
        if self.hand_tracker is not None:
            return True
        model_path = Path(__file__).resolve().parents[2] / "models" / "hand_landmarker.task"
        try:
            self.hand_tracker = HandTracker(model_path)
            return True
        except (FileNotFoundError, RuntimeError) as exc:
            self.camera_info_labels["TAKIP"].configure(text="EL HATA", foreground=COLORS["red"])
            messagebox.showerror("El Takibi Hatasi", str(exc))
            return False

    def calibrate_center(self) -> None:
        wheel_ok = self.steering_processor.calibrate_center()
        head_ok = self.head_tracker.calibrate_center() if (self.head_look_var.get() and self.head_tracker is not None) else False
        if wheel_ok or head_ok:
            self.camera_status.configure(text="MERKEZ SIFIRLANDI", foreground=COLORS["cyan"])
            self.after(1200, lambda: self.camera_status.configure(text="CANLI", foreground=COLORS["green"]) if self.camera_running else None)
        else:
            messagebox.showinfo("Kalibrasyon", "Merkezi sifirlamak icin once direksiyonun (veya iki elin / yuzunun) kamerada gorunmesi gerekir.")

    def create_marker_sheet(self) -> None:
        output_path = Path(__file__).resolve().parents[2] / "assets" / "handwheel_aruco_a4.png"
        try:
            saved = generate_marker_sheet(output_path)
            messagebox.showinfo(
                "Etiket Sablonu Hazir",
                f"A4 yazdirilabilir ArUco sablonu olusturuldu:\n\n{saved}\n\n"
                "Mat A4 kagida %100 (Gercek Boyut) yazdirip kesikli cizgiden keserek kopuk direksiyonuna yapistirabilirsin.",
            )
        except OSError as exc:
            messagebox.showerror("Sablon Hatasi", str(exc))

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

    def _write_vjoy_frame(self, control_frame: ControlFrame) -> None:
        if self.device is None:
            return
        try:
            self.device.write(control_frame)
        except VJoyError as exc:
            self.disconnect_vjoy()
            messagebox.showerror("vJoy Yazma Hatasi", str(exc))

    def _update_camera_frame(self) -> None:
        if not self.camera_running or self.camera is None:
            return

        frame, fps = self.camera.latest()
        if frame is None:
            self.after(15, self._update_camera_frame)
            return

        frame = cv2.flip(frame, 1)
        frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        now = time.perf_counter()
        self._frame_counter += 1

        # Optional head look tracking (every 2nd frame for low CPU overhead)
        look_x = 0.0
        if self.head_look_var.get() and self.head_tracker is not None:
            if self._frame_counter % 2 == 0:
                self._last_head_result = self.head_tracker.process(frame, now=now)
            look_x = self._last_head_result.look_x
            HeadLookTracker.draw(frame, self._last_head_result)

        mode = self.tracking_mode.get()
        if mode == MODE_ARUCO:
            self._process_aruco_frame(frame, now, look_x)
        else:
            self._process_hand_frame(frame, now, look_x)

        canvas_width = max(self.camera_canvas.winfo_width(), 1)
        canvas_height = max(self.camera_canvas.winfo_height(), 1)
        frame_height, frame_width = frame.shape[:2]
        scale = min(canvas_width / frame_width, canvas_height / frame_height)
        target_size = (max(1, int(frame_width * scale)), max(1, int(frame_height * scale)))
        frame = cv2.resize(frame, target_size, interpolation=cv2.INTER_AREA)

        cv2.putText(frame, f"{fps:.0f} FPS", (16, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (54, 214, 199), 2, cv2.LINE_AA)

        self.camera_image = ImageTk.PhotoImage(Image.fromarray(frame))
        self.camera_canvas.delete("all")
        self.camera_canvas.create_image(canvas_width / 2, canvas_height / 2, image=self.camera_image, anchor="center")
        self.after(15, self._update_camera_frame)

    def _process_aruco_frame(self, frame, now: float, look_x: float) -> None:
        result = self.aruco_tracker.process(frame, now=now)
        steering, centered_angle, in_grace = self.steering_processor.update(
            result.raw_angle_degrees if result.wheel_detected else None,
            now=now,
        )

        # Optional Hybrid Mode: free-hand MediaPipe cab gestures (every 2nd frame)
        buttons = (False,) * len(CAB_BUTTON_LABELS)
        if self.hybrid_gestures_var.get() and self.hand_tracker is not None:
            if self._frame_counter % 2 == 1:
                actions, hands = self.hand_tracker.process_cab_gestures(frame)
                self._last_cab_hands = hands
                self._last_cab_buttons = self.cab_controller.update(actions, now=now)
            else:
                self._last_cab_buttons = self.cab_controller.update([], now=now)
            buttons = self._last_cab_buttons
            if self._last_cab_hands:
                HandTracker.draw(frame, self._last_cab_hands)

        self.aruco_tracker.draw(frame, result, centered_angle=centered_angle)

        if result.wheel_detected:
            self.camera_info_labels["TAKIP"].configure(text="DIREKSIYON OK", foreground=COLORS["green"])
            stable_state = self.gesture_stabilizer.update(result.drive_state)
            throttle_target = 1.0 if stable_state == DriveState.THROTTLE else 0.0
            brake_target = 1.0 if stable_state == DriveState.BRAKE else 0.0
            throttle = self.throttle_ramp.update(throttle_target, now=now)
            brake = self.brake_ramp.update(brake_target, now=now)
            control_frame = ControlFrame(steering, throttle, brake, look_x=look_x, buttons=buttons)
            self._apply_control_frame(control_frame)

            cv2.putText(
                frame,
                f"STEERING {steering:+.2f}  ANGLE {centered_angle:+.1f} / +-{self.max_angle_var.get():.0f}",
                (16, 54),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.50,
                (255, 191, 91),
                2,
                cv2.LINE_AA,
            )
            if self.pedal_markers_var.get():
                b_txt = "FREN!" if result.brake_active else ("HAZIR" if result.brake_armed else "BEKLE")
                t_txt = "GAZ!" if result.throttle_active else ("HAZIR" if result.throttle_armed else "BEKLE")
                pedal_line = f"ID1(FREN): {b_txt}  ID2(GAZ): {t_txt}  STATE: {stable_state.name}"
            else:
                pedal_line = "PEDAL ETIKETLERI KAPALI (SADECE DIREKSIYON)"
            cv2.putText(
                frame,
                pedal_line,
                (16, 78),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.46,
                (255, 100, 116) if stable_state == DriveState.BRAKE else (86, 217, 139),
                2,
                cv2.LINE_AA,
            )
            if self.cab_controller.active_action:
                cv2.putText(
                    frame,
                    f"KABIN JESTI: {self.cab_controller.active_action}",
                    (16, 102),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.50,
                    (54, 214, 199),
                    2,
                    cv2.LINE_AA,
                )
        else:
            status_text = "TUTULUYOR" if in_grace else "ID 0 ARANIYOR"
            self.camera_info_labels["TAKIP"].configure(text=status_text, foreground=COLORS["amber"])
            if not in_grace:
                self.gesture_stabilizer.reset()
            throttle = self.throttle_ramp.update(0.0, now=now)
            brake = self.brake_ramp.update(0.0, now=now)
            control_frame = ControlFrame(steering=steering, throttle=throttle, brake=brake, look_x=look_x, buttons=buttons)
            self._apply_control_frame(control_frame)
            cv2.putText(
                frame,
                "DIREKSIYON ETIKETI (ID 0) BEKLENIYOR..." if not in_grace else "ANLIK KAYIP - ACI KORUNUYOR",
                (16, 54),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.50,
                (255, 191, 91),
                2,
                cv2.LINE_AA,
            )

    def _process_hand_frame(self, frame, now: float, look_x: float) -> None:
        if self.hand_tracker is None:
            return
        tracking, hands = self.hand_tracker.process(frame)
        self.hand_tracker.draw(frame, hands)
        self.camera_info_labels["TAKIP"].configure(
            text=f"{tracking.hand_count}/2 EL",
            foreground=COLORS["green"] if tracking.hand_count == 2 else COLORS["amber"],
        )

        steering, centered_angle, in_grace = self.steering_processor.update(
            tracking.angle_degrees if tracking.steering is not None else None,
            now=now,
        )

        if tracking.steering is not None:
            stable_state = self.gesture_stabilizer.update(tracking.drive_state)
            throttle_target = 1.0 if stable_state == DriveState.THROTTLE else 0.0
            brake_target = 1.0 if stable_state == DriveState.BRAKE else 0.0
            throttle = self.throttle_ramp.update(throttle_target, now=now)
            brake = self.brake_ramp.update(brake_target, now=now)
            control_frame = ControlFrame(steering, throttle, brake, look_x=look_x)
            self._apply_control_frame(control_frame)

            cv2.putText(
                frame,
                f"STEERING {steering:+.2f}  ANGLE {centered_angle:+.1f} / +-{self.max_angle_var.get():.0f}",
                (16, 54),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.50,
                (255, 191, 91),
                2,
                cv2.LINE_AA,
            )
            gesture_text = " / ".join(tracking.gestures)
            cv2.putText(
                frame,
                f"GESTURE {gesture_text}  STATE {stable_state.name}",
                (16, 78),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.48,
                (86, 217, 139) if stable_state != DriveState.BRAKE else (255, 100, 116),
                2,
                cv2.LINE_AA,
            )
        else:
            if not in_grace:
                self.gesture_stabilizer.reset()
            throttle = self.throttle_ramp.update(0.0, now=now)
            brake = self.brake_ramp.update(0.0, now=now)
            control_frame = ControlFrame(steering=steering, throttle=throttle, brake=brake, look_x=look_x)
            self._apply_control_frame(control_frame)

    def _apply_control_frame(self, control_frame: ControlFrame) -> None:
        self.steering.set(control_frame.steering)
        self.throttle.set(control_frame.throttle)
        self.brake.set(control_frame.brake)
        self._update_gauges(control_frame)
        self._write_vjoy_frame(control_frame)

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
            caps = f"vJoy bagli ({device.button_count}B" + (" + RX)" if device.has_rx_axis else ")")
            self._set_connection_status(caps, COLORS["cyan"])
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
        self._write_vjoy_frame(frame)

    def _current_frame(self) -> ControlFrame:
        return ControlFrame(self.steering.get(), self.throttle.get(), self.brake.get())

    def _write_current_frame(self) -> None:
        self._write_vjoy_frame(self._current_frame())

    def _update_gauges(self, frame: ControlFrame) -> None:
        self.steering_gauge.set_value(frame.steering)
        self.throttle_gauge.set_value(frame.throttle)
        self.brake_gauge.set_value(frame.brake)
        self.look_gauge.set_value(frame.look_x)
        self.drive_state.set(frame.drive_state.name)
        state_colors = {
            DriveState.COAST: COLORS["green"],
            DriveState.THROTTLE: COLORS["amber"],
            DriveState.BRAKE: COLORS["red"],
        }
        self.state_label.configure(foreground=state_colors[frame.drive_state])
        for idx, pill in enumerate(self.cab_button_pills):
            active = idx < len(frame.buttons) and frame.buttons[idx]
            pill.configure(
                background=COLORS["cyan"] if active else COLORS["panel_alt"],
                foreground="#071311" if active else COLORS["muted"],
            )

    def neutralize(self) -> None:
        self.steering_processor.reset()
        self.gesture_stabilizer.reset()
        self.cab_controller.reset()
        self.throttle_ramp.reset()
        self.brake_ramp.reset()
        if self.head_tracker is not None:
            self.head_tracker.reset()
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
