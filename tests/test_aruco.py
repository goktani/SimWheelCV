import unittest

from handwheel.aruco_tracking import (
    BRAKE_MARKER_ID,
    THROTTLE_MARKER_ID,
    WHEEL_MARKER_ID,
    AngleUnwrapper,
    ArucoWheelTracker,
    DetectedMarker,
    marker_angle_degrees,
)
from handwheel.controls import DriveState


def _make_marker(marker_id: int, top_left: tuple[float, float], top_right: tuple[float, float]) -> DetectedMarker:
    dx = top_right[0] - top_left[0]
    dy = top_right[1] - top_left[1]
    bottom_right = (top_right[0] - dy, top_right[1] + dx)
    bottom_left = (top_left[0] - dy, top_left[1] + dx)
    corners = (top_left, top_right, bottom_right, bottom_left)
    cx = sum(pt[0] for pt in corners) / 4.0
    cy = sum(pt[1] for pt in corners) / 4.0
    return DetectedMarker(marker_id=marker_id, corners=corners, center=(cx, cy))


class AngleUnwrapperTests(unittest.TestCase):
    def test_unwraps_past_180_degrees_smoothly(self) -> None:
        unwrapper = AngleUnwrapper()

        self.assertAlmostEqual(unwrapper.update(170.0), 170.0)
        self.assertAlmostEqual(unwrapper.update(-170.0), 190.0)
        self.assertAlmostEqual(unwrapper.update(-150.0), 210.0)

    def test_unwraps_negative_turns_smoothly(self) -> None:
        unwrapper = AngleUnwrapper()

        self.assertAlmostEqual(unwrapper.update(-170.0), -170.0)
        self.assertAlmostEqual(unwrapper.update(175.0), -185.0)


class MarkerAngleTests(unittest.TestCase):
    def test_level_marker_is_zero_degrees(self) -> None:
        angle = marker_angle_degrees([(100.0, 100.0), (200.0, 100.0), (200.0, 200.0), (100.0, 200.0)])

        self.assertAlmostEqual(angle, 0.0)

    def test_driver_right_turn_is_positive(self) -> None:
        # In unflipped webcam view, driver clockwise turn tilts top-right upward (smaller y).
        angle = marker_angle_degrees([(100.0, 150.0), (150.0, 100.0), (200.0, 150.0), (150.0, 200.0)])

        self.assertAlmostEqual(angle, 45.0)


class ArucoPedalLogicTests(unittest.TestCase):
    def test_pedal_markers_auto_arm_and_trigger_when_covered(self) -> None:
        tracker = ArucoWheelTracker.__new__(ArucoWheelTracker)
        tracker._unwrapper = AngleUnwrapper()
        tracker.brake_armed = False
        tracker.throttle_armed = False

        wheel = _make_marker(WHEEL_MARKER_ID, (100.0, 100.0), (200.0, 100.0))
        brake = _make_marker(BRAKE_MARKER_ID, (20.0, 100.0), (50.0, 100.0))
        throttle = _make_marker(THROTTLE_MARKER_ID, (250.0, 100.0), (280.0, 100.0))

        # Before ID 1/2 are ever seen, only ID 0 is visible -> should stay COAST (not stuck braking).
        res0 = tracker.evaluate_detected_markers([wheel], pedal_markers_enabled=True)
        self.assertEqual(res0.drive_state, DriveState.COAST)
        self.assertFalse(res0.brake_armed)
        self.assertFalse(res0.throttle_armed)

        # All 3 visible -> arms ID 1 & ID 2, stays COAST.
        res1 = tracker.evaluate_detected_markers([wheel, brake, throttle], pedal_markers_enabled=True)
        self.assertEqual(res1.drive_state, DriveState.COAST)
        self.assertTrue(res1.brake_armed)
        self.assertTrue(res1.throttle_armed)

        # Right thumb covers ID 2 -> THROTTLE.
        res2 = tracker.evaluate_detected_markers([wheel, brake], pedal_markers_enabled=True)
        self.assertEqual(res2.drive_state, DriveState.THROTTLE)

        # Left thumb covers ID 1 (even if ID 2 also covered) -> BRAKE has priority.
        res3 = tracker.evaluate_detected_markers([wheel], pedal_markers_enabled=True)
        self.assertEqual(res3.drive_state, DriveState.BRAKE)

        # When pedal markers are disabled -> stays COAST.
        res4 = tracker.evaluate_detected_markers([wheel], pedal_markers_enabled=False)
        self.assertEqual(res4.drive_state, DriveState.COAST)


if __name__ == "__main__":
    unittest.main()
