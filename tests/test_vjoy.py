import unittest

from handwheel.outputs.vjoy import VJoyDevice


class VJoyScalingTests(unittest.TestCase):
    def test_centered_axis_scaling(self) -> None:
        self.assertEqual(VJoyDevice.scale_axis(-1.0, 0, 32768, centered=True), 0)
        self.assertEqual(VJoyDevice.scale_axis(0.0, 0, 32768, centered=True), 16384)
        self.assertEqual(VJoyDevice.scale_axis(1.0, 0, 32768, centered=True), 32768)

    def test_pedal_axis_scaling(self) -> None:
        self.assertEqual(VJoyDevice.scale_axis(0.0, 1, 32768, centered=False), 1)
        self.assertEqual(VJoyDevice.scale_axis(1.0, 1, 32768, centered=False), 32768)

    def test_scaling_clamps_input(self) -> None:
        self.assertEqual(VJoyDevice.scale_axis(-2.0, 0, 100, centered=True), 0)
        self.assertEqual(VJoyDevice.scale_axis(2.0, 0, 100, centered=False), 100)

    def test_invalid_axis_range_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            VJoyDevice.scale_axis(0.0, 100, 100, centered=True)


if __name__ == "__main__":
    unittest.main()
