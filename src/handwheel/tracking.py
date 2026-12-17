from __future__ import annotations

import math
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import mediapipe as mp

from handwheel.controls import DriveState


HAND_CONNECTIONS = (
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20), (0, 17),
)


@dataclass(frozen=True, slots=True)
class TrackingResult:
    hand_count: int
    steering: float | None
    angle_degrees: float | None
    drive_state: DriveState
    gestures: tuple[str, ...]


def steering_from_points(
    left: tuple[float, float],
    right: tuple[float, float],
    maximum_angle: float = 75.0,
) -> tuple[float, float]:
    if maximum_angle <= 0:
        raise ValueError("maximum angle must be positive")
    angle = math.degrees(math.atan2(right[1] - left[1], right[0] - left[0]))
    steering = max(-1.0, min(1.0, angle / maximum_angle))
    return steering, angle


def _distance(a, b) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


def _point_distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _joint_angle(a, b, c) -> float:
    first = (a.x - b.x, a.y - b.y)
    second = (c.x - b.x, c.y - b.y)
    magnitude = math.hypot(*first) * math.hypot(*second)
    if magnitude == 0:
        return 0.0
    cosine = max(-1.0, min(1.0, (first[0] * second[0] + first[1] * second[1]) / magnitude))
    return math.degrees(math.acos(cosine))


def classify_gesture(landmarks) -> str:
    """Classify the project gestures independently of hand orientation."""

    wrist = landmarks[0]
    palm_size = max(_distance(wrist, landmarks[9]), 0.001)
    thumb_extended = (
        _joint_angle(landmarks[2], landmarks[3], landmarks[4]) > 145
        and _distance(landmarks[4], landmarks[5]) > palm_size * 0.65
    )
    index_extended = (
        _joint_angle(landmarks[5], landmarks[6], landmarks[8]) > 150
        and _distance(wrist, landmarks[8]) > _distance(wrist, landmarks[6]) * 1.25
    )
    middle_extended = _distance(wrist, landmarks[12]) > _distance(wrist, landmarks[10]) * 1.2
    ring_extended = _distance(wrist, landmarks[16]) > _distance(wrist, landmarks[14]) * 1.2
    pinky_extended = _distance(wrist, landmarks[20]) > _distance(wrist, landmarks[18]) * 1.2
    other_fingers_folded = not (middle_extended or ring_extended or pinky_extended)

    if index_extended and not thumb_extended and other_fingers_folded:
        return "COAST"
    if thumb_extended and not index_extended and other_fingers_folded:
        return "THROTTLE"
    if not thumb_extended and not index_extended and other_fingers_folded:
        return "BRAKE"
    return "UNKNOWN"


def drive_state_from_gestures(gestures: list[str]) -> DriveState:
    if "BRAKE" in gestures:
        return DriveState.BRAKE
    if "THROTTLE" in gestures:
        return DriveState.THROTTLE
    return DriveState.COAST


CAB_ACTION_BUTTONS: dict[str, int] = {
    "CRUISE": 0,        # vJoy Button 1 -> Hiz Sabitleyici (Cruise Control)
    "HORN": 1,          # vJoy Button 2 -> Korna / Selektor (hold)
    "SIGNAL_LEFT": 2,   # vJoy Button 3 -> Sol Sinyal
    "SIGNAL_RIGHT": 3,  # vJoy Button 4 -> Sag Sinyal
    "WIPERS": 4,        # vJoy Button 5 -> Silecek / Dortlu
}

CAB_BUTTON_LABELS: tuple[str, ...] = ("CC", "KORNA", "SOL", "SAG", "SIL")


def classify_cab_action(landmarks) -> str | None:
    """Classify ETS 2 cab button gestures for Hybrid Mode (free hand)."""
    wrist = landmarks[0]
    palm_size = max(_distance(wrist, landmarks[9]), 0.001)

    index_ext = (
        _joint_angle(landmarks[5], landmarks[6], landmarks[8]) > 150
        and _distance(wrist, landmarks[8]) > _distance(wrist, landmarks[6]) * 1.22
    )
    middle_ext = _distance(wrist, landmarks[12]) > _distance(wrist, landmarks[10]) * 1.18
    ring_ext = _distance(wrist, landmarks[16]) > _distance(wrist, landmarks[14]) * 1.18
    pinky_ext = _distance(wrist, landmarks[20]) > _distance(wrist, landmarks[18]) * 1.18

    # Open palm (4 fingers extended) -> Horn (momentary hold)
    if index_ext and middle_ext and ring_ext and pinky_ext:
        return "HORN"

    # Three fingers (index + middle + ring) -> Wipers / Hazards
    if index_ext and middle_ext and ring_ext and not pinky_ext:
        return "WIPERS"

    # Peace sign (index + middle) -> Cruise Control toggle
    if index_ext and middle_ext and not ring_ext and not pinky_ext:
        return "CRUISE"

    # Single index finger pointing left or right -> Turn signals
    if index_ext and not middle_ext and not ring_ext and not pinky_ext:
        dx = landmarks[8].x - landmarks[5].x
        dy = abs(landmarks[8].y - landmarks[5].y)
        if abs(dx) > palm_size * 0.35 and abs(dx) > dy * 0.85:
            return "SIGNAL_LEFT" if dx < 0 else "SIGNAL_RIGHT"

    return None


class CabGestureController:
    """Converts raw cab gesture detections into debounced vJoy button states."""

    def __init__(
        self,
        *,
        confirm_frames: int = 3,
        pulse_seconds: float = 0.20,
        cooldown_seconds: float = 0.90,
    ) -> None:
        self.confirm_frames = max(1, confirm_frames)
        self.pulse_seconds = pulse_seconds
        self.cooldown_seconds = cooldown_seconds
        self._candidate: str | None = None
        self._streak: int = 0
        self._pulse_until: dict[str, float] = {}
        self._cooldown_until: dict[str, float] = {}
        self.active_action: str | None = None

    def reset(self) -> None:
        self._candidate = None
        self._streak = 0
        self._pulse_until.clear()
        self._cooldown_until.clear()
        self.active_action = None

    def update(self, actions: list[str], now: float | None = None) -> tuple[bool, ...]:
        timestamp = time.perf_counter() if now is None else now
        detected = next((a for a in actions if a in CAB_ACTION_BUTTONS), None)

        if detected == self._candidate and detected is not None:
            self._streak += 1
        elif detected is not None:
            self._candidate = detected
            self._streak = 1
        else:
            self._candidate = None
            self._streak = 0

        buttons = [False] * len(CAB_ACTION_BUTTONS)
        active_name: str | None = None

        if self._candidate is not None and self._streak >= self.confirm_frames:
            if self._candidate == "HORN":
                buttons[CAB_ACTION_BUTTONS["HORN"]] = True
                active_name = "HORN"
            elif timestamp >= self._cooldown_until.get(self._candidate, 0.0):
                self._pulse_until[self._candidate] = timestamp + self.pulse_seconds
                self._cooldown_until[self._candidate] = timestamp + self.cooldown_seconds

        for action, until in list(self._pulse_until.items()):
            if timestamp < until:
                buttons[CAB_ACTION_BUTTONS[action]] = True
                active_name = action
            else:
                del self._pulse_until[action]

        self.active_action = active_name
        return tuple(buttons)


class HandTracker:
    def __init__(self, model_path: str | Path) -> None:
        model_path = Path(model_path)
        if not model_path.exists():
            raise FileNotFoundError(f"Hand tracking model not found: {model_path}")

        options = mp.tasks.vision.HandLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=str(model_path)),
            running_mode=mp.tasks.vision.RunningMode.VIDEO,
            num_hands=2,
            min_hand_detection_confidence=0.55,
            min_hand_presence_confidence=0.55,
            min_tracking_confidence=0.55,
        )
        self.landmarker = mp.tasks.vision.HandLandmarker.create_from_options(options)
        self.started_at = time.perf_counter()
        self.last_timestamp_ms = -1
        self.previous_centers: tuple[tuple[float, float], tuple[float, float]] | None = None

    def _ordered_centers(
        self, centers: list[tuple[float, float]]
    ) -> tuple[tuple[float, float], tuple[float, float]]:
        if len(centers) != 2:
            raise ValueError("exactly two hand centers are required")

        if self.previous_centers is None:
            ordered = tuple(sorted(centers, key=lambda point: point[0]))
        else:
            previous_first, previous_second = self.previous_centers
            direct_cost = _point_distance(centers[0], previous_first) + _point_distance(centers[1], previous_second)
            swapped_cost = _point_distance(centers[1], previous_first) + _point_distance(centers[0], previous_second)
            ordered = (centers[0], centers[1]) if direct_cost <= swapped_cost else (centers[1], centers[0])

        self.previous_centers = ordered
        return ordered

    def process(self, rgb_frame) -> tuple[TrackingResult, list[list[tuple[int, int]]]]:
        timestamp_ms = int((time.perf_counter() - self.started_at) * 1000)
        timestamp_ms = max(timestamp_ms, self.last_timestamp_ms + 1)
        self.last_timestamp_ms = timestamp_ms
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
        result = self.landmarker.detect_for_video(image, timestamp_ms)

        height, width = rgb_frame.shape[:2]
        hands: list[list[tuple[int, int]]] = []
        centers: list[tuple[float, float]] = []
        gestures: list[str] = []
        for landmarks in result.hand_landmarks:
            points = [(int(item.x * width), int(item.y * height)) for item in landmarks]
            hands.append(points)
            gestures.append(classify_gesture(landmarks))
            palm_indices = (0, 5, 9, 13, 17)
            centers.append(
                (
                    sum(landmarks[index].x for index in palm_indices) / len(palm_indices),
                    sum(landmarks[index].y for index in palm_indices) / len(palm_indices),
                )
            )

        steering = None
        angle = None
        if len(centers) == 2:
            left, right = self._ordered_centers(centers)
            steering, angle = steering_from_points(left, right)
        else:
            self.previous_centers = None

        drive_state = drive_state_from_gestures(gestures)
        return TrackingResult(len(hands), steering, angle, drive_state, tuple(gestures)), hands

    def process_cab_gestures(self, rgb_frame) -> tuple[list[str], list[list[tuple[int, int]]]]:
        """Detect ETS 2 cab gestures from any visible hand(s) without steering logic."""
        timestamp_ms = int((time.perf_counter() - self.started_at) * 1000)
        timestamp_ms = max(timestamp_ms, self.last_timestamp_ms + 1)
        self.last_timestamp_ms = timestamp_ms
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
        result = self.landmarker.detect_for_video(image, timestamp_ms)

        height, width = rgb_frame.shape[:2]
        hands: list[list[tuple[int, int]]] = []
        actions: list[str] = []
        for landmarks in result.hand_landmarks:
            points = [(int(item.x * width), int(item.y * height)) for item in landmarks]
            hands.append(points)
            action = classify_cab_action(landmarks)
            if action is not None:
                actions.append(action)
        return actions, hands

    @staticmethod
    def draw(frame, hands: list[list[tuple[int, int]]]) -> None:
        for points in hands:
            for start, end in HAND_CONNECTIONS:
                cv2.line(frame, points[start], points[end], (54, 214, 199), 2, cv2.LINE_AA)
            for point in points:
                cv2.circle(frame, point, 3, (238, 244, 255), -1, cv2.LINE_AA)

        if len(hands) == 2:
            centers = []
            for points in hands:
                palm_indices = (0, 5, 9, 13, 17)
                centers.append(
                    (
                        round(sum(points[index][0] for index in palm_indices) / len(palm_indices)),
                        round(sum(points[index][1] for index in palm_indices) / len(palm_indices)),
                    )
                )
            left, right = sorted(centers, key=lambda point: point[0])
            cv2.line(frame, left, right, (255, 191, 91), 4, cv2.LINE_AA)
            cv2.circle(frame, left, 7, (255, 191, 91), -1, cv2.LINE_AA)
            cv2.circle(frame, right, 7, (255, 191, 91), -1, cv2.LINE_AA)

    def close(self) -> None:
        self.landmarker.close()
