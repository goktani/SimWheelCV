import unittest

from handwheel.controls import ControlFrame, DRIVING_PROFILES, PedalRamp
from handwheel.head_tracking import map_head_offset
from handwheel.tracking import CAB_ACTION_BUTTONS, CabGestureController


class PedalRampTests(unittest.TestCase):
    def test_smooth_ramp_up_and_fast_release(self) -> None:
        ramp = PedalRamp(ramp_up_seconds=0.40, ramp_down_seconds=0.10)
        self.assertAlmostEqual(ramp.update(1.0, now=1.00), 0.0)
        self.assertAlmostEqual(ramp.update(1.0, now=1.20), 0.5)
        self.assertAlmostEqual(ramp.update(1.0, now=1.40), 1.0)
        self.assertAlmostEqual(ramp.update(0.0, now=1.45), 0.5)
        self.assertAlmostEqual(ramp.update(0.0, now=1.50), 0.0)

    def test_instant_profile_zero_ramp(self) -> None:
        ramp = PedalRamp(ramp_up_seconds=0.0, ramp_down_seconds=0.0)
        self.assertAlmostEqual(ramp.update(1.0, now=1.0), 1.0)
        self.assertAlmostEqual(ramp.update(0.0, now=1.1), 0.0)

    def test_profiles_exist(self) -> None:
        self.assertIn("ets2", DRIVING_PROFILES)
        self.assertIn("f1", DRIVING_PROFILES)
        self.assertGreater(DRIVING_PROFILES["ets2"].max_angle, DRIVING_PROFILES["f1"].max_angle)
        self.assertGreater(DRIVING_PROFILES["ets2"].pedal_ramp_seconds, 0.0)


class CabGestureControllerTests(unittest.TestCase):
    def test_cruise_control_pulses_after_confirmation_with_cooldown(self) -> None:
        ctrl = CabGestureController(confirm_frames=3, pulse_seconds=0.20, cooldown_seconds=1.0)
        idx = CAB_ACTION_BUTTONS["CRUISE"]

        self.assertFalse(ctrl.update(["CRUISE"], now=1.00)[idx])
        self.assertFalse(ctrl.update(["CRUISE"], now=1.05)[idx])
        # 3rd frame triggers pulse until 1.30
        self.assertTrue(ctrl.update(["CRUISE"], now=1.10)[idx])
        self.assertTrue(ctrl.update([], now=1.25)[idx])
        # After pulse ends -> False
        self.assertFalse(ctrl.update([], now=1.35)[idx])
        # Still inside cooldown (until 2.10) -> does not re-trigger
        ctrl.update(["CRUISE"], now=1.40)
        ctrl.update(["CRUISE"], now=1.45)
        self.assertFalse(ctrl.update(["CRUISE"], now=1.50)[idx])

    def test_horn_holds_while_gesture_is_maintained(self) -> None:
        ctrl = CabGestureController(confirm_frames=2)
        idx = CAB_ACTION_BUTTONS["HORN"]

        self.assertFalse(ctrl.update(["HORN"], now=1.0)[idx])
        self.assertTrue(ctrl.update(["HORN"], now=1.1)[idx])
        self.assertTrue(ctrl.update(["HORN"], now=1.5)[idx])
        self.assertFalse(ctrl.update([], now=1.6)[idx])


class HeadLookMappingTests(unittest.TestCase):
    def test_deadzone_and_clamping(self) -> None:
        self.assertEqual(map_head_offset(0.10, deadzone=0.16, max_ratio=0.70), 0.0)
        self.assertEqual(map_head_offset(-0.15, deadzone=0.16, max_ratio=0.70), 0.0)
        self.assertAlmostEqual(map_head_offset(0.80, deadzone=0.16, max_ratio=0.70), 1.0)
        self.assertAlmostEqual(map_head_offset(-0.80, deadzone=0.16, max_ratio=0.70), -1.0)

    def test_control_frame_clamps_look_and_buttons(self) -> None:
        frame = ControlFrame(look_x=2.5, buttons=(1, 0, True))
        self.assertEqual(frame.look_x, 1.0)
        self.assertEqual(frame.buttons, (True, False, True))


if __name__ == "__main__":
    unittest.main()
