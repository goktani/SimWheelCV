import unittest

from handwheel.controls import DriveState
from handwheel.tracking import drive_state_from_gestures, steering_from_points


class SteeringGeometryTests(unittest.TestCase):
    def test_level_hands_are_centered(self) -> None:
        steering, angle = steering_from_points((0.2, 0.5), (0.8, 0.5))

        self.assertAlmostEqual(angle, 0.0)
        self.assertAlmostEqual(steering, 0.0)

    def test_right_hand_lower_turns_right(self) -> None:
        steering, angle = steering_from_points((0.2, 0.3), (0.8, 0.7))

        self.assertGreater(angle, 0.0)
        self.assertGreater(steering, 0.0)

    def test_steering_is_clamped(self) -> None:
        steering, _ = steering_from_points((0.5, 0.1), (0.5, 0.9))

        self.assertEqual(steering, 1.0)


class GesturePriorityTests(unittest.TestCase):
    def test_brake_has_highest_priority(self) -> None:
        self.assertEqual(
            drive_state_from_gestures(["THROTTLE", "BRAKE"]),
            DriveState.BRAKE,
        )

    def test_throttle_beats_coast(self) -> None:
        self.assertEqual(
            drive_state_from_gestures(["FIST", "THROTTLE"]),
            DriveState.THROTTLE,
        )

    def test_unknown_gestures_coast(self) -> None:
        self.assertEqual(drive_state_from_gestures(["UNKNOWN"]), DriveState.COAST)


if __name__ == "__main__":
    unittest.main()
