import unittest

from handwheel.controls import (
    ControlFrame,
    DriveState,
    GestureStabilizer,
    SteeringConditioner,
    SteeringConfig,
)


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


class SteeringConditionerTests(unittest.TestCase):
    def test_deadzone_zeroes_small_angles(self) -> None:
        conditioner = SteeringConditioner(
            SteeringConfig(max_angle_degrees=180.0, deadzone_degrees=5.0, smoothing=0.0, curve_exponent=1.0)
        )

        steering, adjusted, active = conditioner.update(4.0, now=1.0)

        self.assertEqual(steering, 0.0)
        self.assertAlmostEqual(adjusted, 4.0)
        self.assertTrue(active)

    def test_center_calibration_shifts_zero_point(self) -> None:
        conditioner = SteeringConditioner(
            SteeringConfig(max_angle_degrees=100.0, deadzone_degrees=0.0, smoothing=0.0, curve_exponent=1.0)
        )
        conditioner.update(15.0, now=1.0)

        self.assertTrue(conditioner.calibrate_center())
        steering, adjusted, _ = conditioner.update(15.0, now=1.1)

        self.assertAlmostEqual(steering, 0.0)
        self.assertAlmostEqual(adjusted, 0.0)

    def test_curve_exponent_softens_center(self) -> None:
        linear = SteeringConditioner(
            SteeringConfig(max_angle_degrees=100.0, deadzone_degrees=0.0, smoothing=0.0, curve_exponent=1.0)
        )
        progressive = SteeringConditioner(
            SteeringConfig(max_angle_degrees=100.0, deadzone_degrees=0.0, smoothing=0.0, curve_exponent=2.0)
        )

        linear_val, _, _ = linear.update(50.0, now=1.0)
        prog_val, _, _ = progressive.update(50.0, now=1.0)

        self.assertAlmostEqual(linear_val, 0.5)
        self.assertAlmostEqual(prog_val, 0.25)

    def test_grace_period_holds_steering_then_ramps_to_zero(self) -> None:
        conditioner = SteeringConditioner(
            SteeringConfig(
                max_angle_degrees=90.0,
                deadzone_degrees=0.0,
                smoothing=0.0,
                curve_exponent=1.0,
                grace_period_seconds=0.2,
                return_rate_per_second=2.0,
            )
        )

        initial, _, active = conditioner.update(90.0, now=1.0)
        self.assertAlmostEqual(initial, 1.0)
        self.assertTrue(active)

        held, _, active = conditioner.update(None, now=1.15)
        self.assertAlmostEqual(held, 1.0)
        self.assertTrue(active)

        ramping, _, active = conditioner.update(None, now=1.35)
        self.assertLess(ramping, 1.0)
        self.assertGreater(ramping, 0.0)
        self.assertFalse(active)

        centered, _, active = conditioner.update(None, now=2.0)
        self.assertAlmostEqual(centered, 0.0)
        self.assertFalse(active)


if __name__ == "__main__":
    unittest.main()
