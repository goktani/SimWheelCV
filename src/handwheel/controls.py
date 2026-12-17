from __future__ import annotations

import math
import time
from collections import Counter, deque
from dataclasses import dataclass
from enum import Enum


class DriveState(str, Enum):
    COAST = "coast"
    THROTTLE = "throttle"
    BRAKE = "brake"


class GestureStabilizer:
    """Requires a repeated majority before changing drive state."""

    def __init__(self, window_size: int = 5, initial: DriveState = DriveState.COAST) -> None:
        if window_size < 1:
            raise ValueError("window size must be positive")
        self.window_size = window_size
        self.current = initial
        self.history: deque[DriveState] = deque(maxlen=window_size)

    def update(self, candidate: DriveState) -> DriveState:
        self.history.append(candidate)
        counts = Counter(self.history)
        required = self.window_size // 2 + 1
        if counts[candidate] >= required:
            self.current = candidate
        return self.current

    def reset(self) -> None:
        self.history.clear()
        self.current = DriveState.COAST


def clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


@dataclass(slots=True)
class SteeringConfig:
    """Tuning parameters for steering response, filtering, and loss recovery."""

    max_angle_degrees: float = 180.0
    deadzone_degrees: float = 3.0
    smoothing: float = 0.35
    curve_exponent: float = 1.35
    grace_period_seconds: float = 0.22
    return_rate_per_second: float = 3.0


class SteeringConditioner:
    """Applies center calibration, deadzone, response curve, EMA smoothing, and grace period."""

    def __init__(self, config: SteeringConfig | None = None) -> None:
        self.config = config or SteeringConfig()
        self.center_offset_degrees: float = 0.0
        self.smoothed_steering: float = 0.0
        self.last_raw_angle: float | None = None
        self._last_valid_time: float | None = None
        self._last_update_time: float | None = None
        self._has_smoothed_value: bool = False

    def calibrate_center(self) -> bool:
        if self.last_raw_angle is None:
            return False
        self.center_offset_degrees = self.last_raw_angle
        self.smoothed_steering = 0.0
        self._has_smoothed_value = False
        return True

    def clear_calibration(self) -> None:
        self.center_offset_degrees = 0.0

    def reset(self, *, clear_calibration: bool = False) -> None:
        self.smoothed_steering = 0.0
        self.last_raw_angle = None
        self._last_valid_time = None
        self._last_update_time = None
        self._has_smoothed_value = False
        if clear_calibration:
            self.center_offset_degrees = 0.0

    def _map_angle_to_steering(self, adjusted_angle: float) -> float:
        max_angle = max(self.config.max_angle_degrees, 1.0)
        deadzone = clamp(self.config.deadzone_degrees, 0.0, max_angle - 0.5)
        magnitude = abs(adjusted_angle)
        if magnitude <= deadzone:
            return 0.0

        effective_span = max(max_angle - deadzone, 1e-6)
        normalized = clamp((magnitude - deadzone) / effective_span, 0.0, 1.0)
        exponent = max(self.config.curve_exponent, 0.2)
        curved = normalized**exponent
        return math.copysign(curved, adjusted_angle)

    def update(
        self,
        raw_angle_degrees: float | None,
        now: float | None = None,
    ) -> tuple[float, float | None, bool]:
        """Returns (steering_value, calibrated_angle_degrees, tracking_active)."""

        timestamp = time.perf_counter() if now is None else now
        dt = 0.0 if self._last_update_time is None else max(0.0, timestamp - self._last_update_time)
        self._last_update_time = timestamp

        if raw_angle_degrees is not None:
            self.last_raw_angle = raw_angle_degrees
            self._last_valid_time = timestamp
            adjusted_angle = raw_angle_degrees - self.center_offset_degrees
            target = self._map_angle_to_steering(adjusted_angle)

            if not self._has_smoothed_value:
                self.smoothed_steering = target
                self._has_smoothed_value = True
            else:
                alpha = 1.0 - clamp(self.config.smoothing, 0.0, 0.95)
                self.smoothed_steering = alpha * target + (1.0 - alpha) * self.smoothed_steering

            return clamp(self.smoothed_steering, -1.0, 1.0), adjusted_angle, True

        if (
            self._last_valid_time is not None
            and (timestamp - self._last_valid_time) <= max(self.config.grace_period_seconds, 0.0)
        ):
            return clamp(self.smoothed_steering, -1.0, 1.0), None, True

        if abs(self.smoothed_steering) > 0.0 and dt > 0.0:
            step = max(self.config.return_rate_per_second, 0.1) * dt
            if abs(self.smoothed_steering) <= step:
                self.smoothed_steering = 0.0
            else:
                self.smoothed_steering -= math.copysign(step, self.smoothed_steering)
        elif dt == 0.0:
            self.smoothed_steering = 0.0

        self._has_smoothed_value = abs(self.smoothed_steering) > 0.0
        return clamp(self.smoothed_steering, -1.0, 1.0), None, False


@dataclass(frozen=True, slots=True)
class ControlFrame:
    """Driver-independent control values for one application frame."""

    steering: float = 0.0
    throttle: float = 0.0
    brake: float = 0.0
    look_x: float = 0.0
    buttons: tuple[bool, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "steering", clamp(self.steering, -1.0, 1.0))
        object.__setattr__(self, "throttle", clamp(self.throttle, 0.0, 1.0))
        object.__setattr__(self, "brake", clamp(self.brake, 0.0, 1.0))
        object.__setattr__(self, "look_x", clamp(self.look_x, -1.0, 1.0))
        object.__setattr__(self, "buttons", tuple(bool(b) for b in self.buttons))

    @property
    def drive_state(self) -> DriveState:
        if self.brake > 0.0:
            return DriveState.BRAKE
        if self.throttle > 0.0:
            return DriveState.THROTTLE
        return DriveState.COAST


NEUTRAL_FRAME = ControlFrame()


@dataclass(frozen=True, slots=True)
class DrivingProfile:
    key: str
    label: str
    max_angle: float
    deadzone_degrees: float
    smoothing: float
    curve_exponent: float
    pedal_ramp_seconds: float


DRIVING_PROFILES: dict[str, DrivingProfile] = {
    "ets2": DrivingProfile(
        key="ets2",
        label="ETS 2 (Tir)",
        max_angle=360.0,
        deadzone_degrees=4.0,
        smoothing=0.45,
        curve_exponent=1.50,
        pedal_ramp_seconds=0.40,
    ),
    "f1": DrivingProfile(
        key="f1",
        label="F1 / Yaris",
        max_angle=180.0,
        deadzone_degrees=2.0,
        smoothing=0.25,
        curve_exponent=1.20,
        pedal_ramp_seconds=0.0,
    ),
}


class PedalRamp:
    """Smoothly ramps digital throttle/brake inputs for realistic truck driving."""

    def __init__(
        self,
        ramp_up_seconds: float = 0.40,
        ramp_down_seconds: float = 0.08,
    ) -> None:
        self.ramp_up_seconds = max(0.0, ramp_up_seconds)
        self.ramp_down_seconds = max(0.0, ramp_down_seconds)
        self.value: float = 0.0
        self._last_time: float | None = None

    def update(self, target: float, now: float | None = None) -> float:
        clamped_target = clamp(target, 0.0, 1.0)
        timestamp = time.perf_counter() if now is None else now
        if self._last_time is None:
            self._last_time = timestamp
            if self.ramp_up_seconds == 0.0 and clamped_target >= self.value:
                self.value = clamped_target
            elif self.ramp_down_seconds == 0.0 and clamped_target <= self.value:
                self.value = clamped_target
            return self.value

        dt = max(0.0, timestamp - self._last_time)
        self._last_time = timestamp

        if clamped_target > self.value:
            if self.ramp_up_seconds <= 0.0:
                self.value = clamped_target
            else:
                self.value = min(clamped_target, self.value + dt / self.ramp_up_seconds)
        elif clamped_target < self.value:
            if self.ramp_down_seconds <= 0.0:
                self.value = clamped_target
            else:
                self.value = max(clamped_target, self.value - dt / self.ramp_down_seconds)
        return self.value

    def reset(self) -> None:
        self.value = 0.0
        self._last_time = None
