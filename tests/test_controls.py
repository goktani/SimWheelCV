import unittest

from handwheel.controls import ControlFrame, DriveState, GestureStabilizer


class ControlFrameTests(unittest.TestCase):
    def test_values_are_clamped(self) -> None:
        frame = ControlFrame(steering=2.0, throttle=-1.0, brake=3.0)

        self.assertEqual(frame.steering, 1.0)
        self.assertEqual(frame.throttle, 0.0)
        self.assertEqual(frame.brake, 1.0)

    def test_brake_has_priority_over_throttle(self) -> None:
        frame = ControlFrame(throttle=1.0, brake=0.25)

        self.assertEqual(frame.drive_state, DriveState.BRAKE)

    def test_throttle_has_priority_over_coast(self) -> None:
        self.assertEqual(ControlFrame(throttle=0.25).drive_state, DriveState.THROTTLE)

    def test_empty_frame_is_coasting(self) -> None:
        self.assertEqual(ControlFrame().drive_state, DriveState.COAST)


class GestureStabilizerTests(unittest.TestCase):
    def test_state_changes_after_majority(self) -> None:
        stabilizer = GestureStabilizer(window_size=5)

        self.assertEqual(stabilizer.update(DriveState.THROTTLE), DriveState.COAST)
        self.assertEqual(stabilizer.update(DriveState.THROTTLE), DriveState.COAST)
        self.assertEqual(stabilizer.update(DriveState.THROTTLE), DriveState.THROTTLE)

    def test_reset_returns_to_coast(self) -> None:
        stabilizer = GestureStabilizer(window_size=3)
        stabilizer.update(DriveState.BRAKE)
        stabilizer.update(DriveState.BRAKE)

        stabilizer.reset()

        self.assertEqual(stabilizer.current, DriveState.COAST)


if __name__ == "__main__":
    unittest.main()
