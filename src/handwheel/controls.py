from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from collections import Counter, deque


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


@dataclass(frozen=True, slots=True)
class ControlFrame:
    """Driver-independent control values for one application frame."""

    steering: float = 0.0
    throttle: float = 0.0
    brake: float = 0.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "steering", clamp(self.steering, -1.0, 1.0))
        object.__setattr__(self, "throttle", clamp(self.throttle, 0.0, 1.0))
        object.__setattr__(self, "brake", clamp(self.brake, 0.0, 1.0))

    @property
    def drive_state(self) -> DriveState:
        if self.brake > 0.0:
            return DriveState.BRAKE
        if self.throttle > 0.0:
            return DriveState.THROTTLE
        return DriveState.COAST


NEUTRAL_FRAME = ControlFrame()
