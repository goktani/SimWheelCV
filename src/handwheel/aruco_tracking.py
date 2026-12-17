from __future__ import annotations

import math
from dataclasses import dataclass

import cv2

from handwheel.controls import DriveState


ARUCO_DICT_NAME = cv2.aruco.DICT_4X4_50
WHEEL_MARKER_ID = 0
BRAKE_MARKER_ID = 1
THROTTLE_MARKER_ID = 2


class AngleUnwrapper:
    """Tracks continuous multi-turn rotation across +/-180 degree wrap boundaries."""

    def __init__(self) -> None:
        self._previous_wrapped: float | None = None
        self._unwrapped: float = 0.0

    def update(self, wrapped_angle_degrees: float) -> float:
        if self._previous_wrapped is None:
            self._previous_wrapped = wrapped_angle_degrees
            self._unwrapped = wrapped_angle_degrees
            return self._unwrapped

        delta = (wrapped_angle_degrees - self._previous_wrapped + 180.0) % 360.0 - 180.0
        self._unwrapped += delta
        self._previous_wrapped = wrapped_angle_degrees
        return self._unwrapped

    def reset(self) -> None:
        self._previous_wrapped = None
        self._unwrapped = 0.0


def marker_angle_degrees(corners: list[tuple[float, float]] | tuple[tuple[float, float], ...]) -> float:
    """Compute driver-perspective steering angle from ArUco top-edge corners (TL -> TR).

    In an unflipped webcam image facing the driver, turning the wheel clockwise (right)
    rotates the marker counter-clockwise in image coordinates, so the image angle is negated
    to produce positive right steering and negative left steering.
    """

    top_left, top_right = corners[0], corners[1]
    dx = float(top_right[0] - top_left[0])
    dy = float(top_right[1] - top_left[1])
    return -math.degrees(math.atan2(dy, dx))


@dataclass(frozen=True, slots=True)
class DetectedMarker:
    marker_id: int
    corners: tuple[tuple[float, float], ...]
    center: tuple[float, float]


@dataclass(frozen=True, slots=True)
class ArucoTrackingResult:
    wheel_detected: bool
    angle_degrees: float | None
    drive_state: DriveState
    detected_ids: tuple[int, ...]
    markers: tuple[DetectedMarker, ...]
    brake_armed: bool
    throttle_armed: bool
    pedal_markers_enabled: bool


class ArucoWheelTracker:
    """Tracks a physical circular wheel with a center ArUco marker and optional thumb markers."""

    def __init__(self) -> None:
        dictionary = cv2.aruco.getPredefinedDictionary(ARUCO_DICT_NAME)
        parameters = cv2.aruco.DetectorParameters()
        parameters.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
        self._detector = cv2.aruco.ArucoDetector(dictionary, parameters)
        self._unwrapper = AngleUnwrapper()
        self.brake_armed = False
        self.throttle_armed = False

    def reset(self, *, reset_arms: bool = False) -> None:
        self._unwrapper.reset()
        if reset_arms:
            self.brake_armed = False
            self.throttle_armed = False

    def evaluate_detected_markers(
        self,
        markers: list[DetectedMarker],
        *,
        pedal_markers_enabled: bool = True,
    ) -> ArucoTrackingResult:
        by_id = {marker.marker_id: marker for marker in markers}
        detected_ids = tuple(sorted(by_id.keys()))
        wheel = by_id.get(WHEEL_MARKER_ID)

        if wheel is None:
            return ArucoTrackingResult(
                wheel_detected=False,
                angle_degrees=None,
                drive_state=DriveState.COAST,
                detected_ids=detected_ids,
                markers=tuple(markers),
                brake_armed=self.brake_armed,
                throttle_armed=self.throttle_armed,
                pedal_markers_enabled=pedal_markers_enabled,
            )

        wrapped_angle = marker_angle_degrees(wheel.corners)
        angle = self._unwrapper.update(wrapped_angle)

        if BRAKE_MARKER_ID in by_id:
            self.brake_armed = True
        if THROTTLE_MARKER_ID in by_id:
            self.throttle_armed = True

        brake_active = pedal_markers_enabled and self.brake_armed and (BRAKE_MARKER_ID not in by_id)
        throttle_active = pedal_markers_enabled and self.throttle_armed and (THROTTLE_MARKER_ID not in by_id)

        if brake_active:
            drive_state = DriveState.BRAKE
        elif throttle_active:
            drive_state = DriveState.THROTTLE
        else:
            drive_state = DriveState.COAST

        return ArucoTrackingResult(
            wheel_detected=True,
            angle_degrees=angle,
            drive_state=drive_state,
            detected_ids=detected_ids,
            markers=tuple(markers),
            brake_armed=self.brake_armed,
            throttle_armed=self.throttle_armed,
            pedal_markers_enabled=pedal_markers_enabled,
        )

    def process(self, unflipped_rgb_frame, *, pedal_markers_enabled: bool = True) -> ArucoTrackingResult:
        gray = cv2.cvtColor(unflipped_rgb_frame, cv2.COLOR_RGB2GRAY)
        raw_corners, raw_ids, _ = self._detector.detectMarkers(gray)

        markers: list[DetectedMarker] = []
        if raw_ids is not None:
            for corner_group, id_array in zip(raw_corners, raw_ids):
                marker_id = int(id_array[0])
                pts = tuple((float(pt[0]), float(pt[1])) for pt in corner_group[0])
                cx = sum(pt[0] for pt in pts) / 4.0
                cy = sum(pt[1] for pt in pts) / 4.0
                markers.append(DetectedMarker(marker_id=marker_id, corners=pts, center=(cx, cy)))

        return self.evaluate_detected_markers(markers, pedal_markers_enabled=pedal_markers_enabled)

    @staticmethod
    def draw(frame, result: ArucoTrackingResult, *, mirror_x: bool = True) -> None:
        height, width = frame.shape[:2]

        def map_pt(pt: tuple[float, float]) -> tuple[int, int]:
            x = (width - 1 - pt[0]) if mirror_x else pt[0]
            return (round(x), round(pt[1]))

        colors = {
            WHEEL_MARKER_ID: (54, 214, 199),
            BRAKE_MARKER_ID: (255, 100, 116),
            THROTTLE_MARKER_ID: (86, 217, 139),
        }
        labels = {
            WHEEL_MARKER_ID: "WHEEL (0)",
            BRAKE_MARKER_ID: "FREN (1)",
            THROTTLE_MARKER_ID: "GAZ (2)",
        }

        for marker in result.markers:
            color = colors.get(marker.marker_id, (255, 191, 91))
            mapped = [map_pt(pt) for pt in marker.corners]
            for index in range(4):
                cv2.line(frame, mapped[index], mapped[(index + 1) % 4], color, 3, cv2.LINE_AA)

            center = map_pt(marker.center)
            cv2.circle(frame, center, 5, color, -1, cv2.LINE_AA)

            if marker.marker_id == WHEEL_MARKER_ID:
                top_mid = (
                    round((mapped[0][0] + mapped[1][0]) / 2),
                    round((mapped[0][1] + mapped[1][1]) / 2),
                )
                cv2.line(frame, center, top_mid, (255, 191, 91), 3, cv2.LINE_AA)
                cv2.circle(frame, top_mid, 6, (255, 191, 91), -1, cv2.LINE_AA)

            label = labels.get(marker.marker_id, f"ID {marker.marker_id}")
            cv2.putText(
                frame,
                label,
                (center[0] - 40, max(20, center[1] - 12)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                color,
                2,
                cv2.LINE_AA,
            )
