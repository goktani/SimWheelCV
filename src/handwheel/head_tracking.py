from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import time

import cv2
import numpy as np

from handwheel.controls import clamp


@dataclass(frozen=True, slots=True)
class HeadLookResult:
    face_detected: bool
    look_x: float
    face_box: tuple[int, int, int, int] | None


def map_head_offset(
    offset_ratio: float,
    *,
    deadzone: float = 0.16,
    max_ratio: float = 0.70,
    curve: float = 1.25,
) -> float:
    """Map normalized horizontal head offset to [-1.0, 1.0] for ETS 2 cabin look."""
    if max_ratio <= deadzone:
        raise ValueError("max_ratio must be greater than deadzone")
    magnitude = abs(offset_ratio)
    if magnitude <= deadzone:
        return 0.0
    normalized = clamp((magnitude - deadzone) / (max_ratio - deadzone), 0.0, 1.0)
    return math.copysign(math.pow(normalized, curve), offset_ratio)


class HeadLookTracker:
    """Zero-dependency left/right head look tracker using OpenCV Haar cascade."""

    def __init__(
        self,
        *,
        deadzone: float = 0.16,
        max_ratio: float = 0.70,
        smoothing: float = 0.55,
        loss_decay_seconds: float = 0.5,
    ) -> None:
        cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        if not cascade_path.exists():
            raise FileNotFoundError(f"OpenCV face cascade not found: {cascade_path}")
        self.cascade = cv2.CascadeClassifier(str(cascade_path))
        self.deadzone = deadzone
        self.max_ratio = max_ratio
        self.smoothing = smoothing
        self.loss_decay_seconds = loss_decay_seconds

        self.neutral_cx: float | None = None
        self.last_cx: float | None = None
        self.filtered_look_x: float = 0.0
        self._last_seen_time: float | None = None
        self._last_box: tuple[int, int, int, int] | None = None

    def calibrate_center(self) -> bool:
        if self.last_cx is None:
            return False
        self.neutral_cx = self.last_cx
        self.filtered_look_x = 0.0
        return True

    def reset(self, *, clear_center: bool = False) -> None:
        if clear_center:
            self.neutral_cx = None
        self.last_cx = None
        self.filtered_look_x = 0.0
        self._last_seen_time = None
        self._last_box = None

    def process(self, mirrored_rgb_frame: np.ndarray, now: float | None = None) -> HeadLookResult:
        timestamp = time.perf_counter() if now is None else now
        height, width = mirrored_rgb_frame.shape[:2]

        # Downscale by 2x for ~1-2 ms detection latency
        small = cv2.resize(mirrored_rgb_frame, (width // 2, height // 2), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
        faces = self.cascade.detectMultiScale(
            gray,
            scaleFactor=1.15,
            minNeighbors=5,
            minSize=(36, 36),
        )

        if len(faces) == 0:
            if self._last_seen_time is not None:
                elapsed = max(0.0, timestamp - self._last_seen_time)
                if elapsed < self.loss_decay_seconds:
                    ratio = 1.0 - (elapsed / self.loss_decay_seconds)
                    self.filtered_look_x *= ratio
                else:
                    self.filtered_look_x = 0.0
            else:
                self.filtered_look_x = 0.0
            self._last_box = None
            return HeadLookResult(False, self.filtered_look_x, None)

        # Pick largest detected face
        fx, fy, fw, fh = max(faces, key=lambda rect: int(rect[2]) * int(rect[3]))
        box = (int(fx * 2), int(fy * 2), int(fw * 2), int(fh * 2))
        self._last_box = box
        self._last_seen_time = timestamp

        cx = box[0] + box[2] / 2.0
        self.last_cx = cx
        if self.neutral_cx is None:
            self.neutral_cx = cx

        offset_ratio = (cx - self.neutral_cx) / max(float(box[2]), 1.0)
        target = map_head_offset(offset_ratio, deadzone=self.deadzone, max_ratio=self.max_ratio)
        alpha = 1.0 - clamp(self.smoothing, 0.0, 0.90)
        self.filtered_look_x = alpha * target + (1.0 - alpha) * self.filtered_look_x
        return HeadLookResult(True, self.filtered_look_x, box)

    @staticmethod
    def draw(mirrored_rgb_frame: np.ndarray, result: HeadLookResult) -> None:
        if result.face_box is not None:
            x, y, w, h = result.face_box
            cv2.rectangle(mirrored_rgb_frame, (x, y), (x + w, y + h), (54, 214, 199), 1, cv2.LINE_AA)
            cx = x + w // 2
            cv2.circle(mirrored_rgb_frame, (cx, y + h // 2), 4, (54, 214, 199), -1, cv2.LINE_AA)
