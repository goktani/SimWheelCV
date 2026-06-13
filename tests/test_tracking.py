import math
import unittest

from handwheel.controls import DriveState
from handwheel.tracking import HandTracker, drive_state_from_gestures, steering_from_points


class SteeringGeometryTests(unittest.TestCase):
    def test_level_hands_are_centered(self) -> None:
        steering, angle = steering_from_points((0.2, 0.5), (0.8, 0.5))

        self.assertAlmostEqual(angle, 0.0)
        self.assertAlmostEqual(steering, 0.0)

    def test_right_hand_lower_turns_right(self) -> None:
        steering, angle = steering_from_points((0.2, 0.3), (0.8, 0.7))

        self.assertGreater(angle, 0.0)
        self.assertGreater(steering, 0.0)

    def test_forty_five_degrees_is_sixty_percent(self) -> None:
        steering, angle = steering_from_points((0.0, 0.0), (1.0, 1.0))

        self.assertAlmostEqual(angle, 45.0)
        self.assertAlmostEqual(steering, 0.6)

    def test_full_turn_requires_seventy_five_degrees(self) -> None:
        radians = math.radians(75.0)
        steering, angle = steering_from_points((0.0, 0.0), (math.cos(radians), math.sin(radians)))

        self.assertAlmostEqual(angle, 75.0)
        self.assertAlmostEqual(steering, 1.0)

    def test_steering_is_clamped(self) -> None:
        steering, _ = steering_from_points((0.5, 0.1), (0.5, 0.9))

        self.assertEqual(steering, 1.0)

    def test_invalid_maximum_angle_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            steering_from_points((0.0, 0.0), (1.0, 0.0), maximum_angle=0.0)

    def test_hand_identity_does_not_flip_when_axis_is_crossed(self) -> None:
        tracker = HandTracker.__new__(HandTracker)
        tracker.previous_centers = None
        first = tracker._ordered_centers([(0.40, 0.30), (0.60, 0.70)])
        second = tracker._ordered_centers([(0.51, 0.28), (0.49, 0.72)])

        _, first_angle = steering_from_points(*first)
        second_steering, second_angle = steering_from_points(*second)

        self.assertGreater(first_angle, 0.0)
        self.assertGreater(second_angle, 0.0)
        self.assertEqual(second_steering, 1.0)


class GesturePriorityTests(unittest.TestCase):
    def test_brake_has_highest_priority(self) -> None:
        self.assertEqual(
            drive_state_from_gestures(["THROTTLE", "BRAKE"]),
            DriveState.BRAKE,
        )

    def test_throttle_beats_coast(self) -> None:
        self.assertEqual(
            drive_state_from_gestures(["COAST", "THROTTLE"]),
            DriveState.THROTTLE,
        )

    def test_fist_brakes(self) -> None:
        self.assertEqual(drive_state_from_gestures(["BRAKE"]), DriveState.BRAKE)

    def test_index_gesture_coasts(self) -> None:
        self.assertEqual(drive_state_from_gestures(["COAST"]), DriveState.COAST)

    def test_unknown_gestures_coast(self) -> None:
        self.assertEqual(drive_state_from_gestures(["UNKNOWN"]), DriveState.COAST)


if __name__ == "__main__":
    unittest.main()
