from __future__ import annotations

import argparse
import sys
import time

from handwheel.controls import ControlFrame
from handwheel.markers import generate_aruco_sheet
from handwheel.outputs.vjoy import VJoyDevice, VJoyError


def show_status(device_id: int) -> int:
    device = VJoyDevice(device_id)
    print(f"vJoy DLL: {device.dll_path}")
    print(f"Device {device_id}: {device.status().name.lower()}")
    return 0


def run_test(device_id: int, delay: float) -> int:
    sequence = (
        ("steering left", ControlFrame(steering=-1.0)),
        ("steering center", ControlFrame()),
        ("steering right", ControlFrame(steering=1.0)),
        ("steering center", ControlFrame()),
        ("full throttle", ControlFrame(throttle=1.0)),
        ("coast", ControlFrame()),
        ("full brake", ControlFrame(brake=1.0)),
        ("neutral", ControlFrame()),
    )

    print(f"Acquiring vJoy device {device_id}...")
    with VJoyDevice(device_id) as device:
        for label, frame in sequence:
            print(label)
            device.write(frame)
            time.sleep(delay)
    print("vJoy test completed; controls returned to neutral.")
    return 0


def run_markers(output: str) -> int:
    path = generate_aruco_sheet(output)
    print(f"Printable A4 ArUco marker sheet saved to: {path.resolve()}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="HandWheel vJoy diagnostics and marker tools")
    parser.add_argument("command", choices=("status", "test", "markers"))
    parser.add_argument("--device", type=int, default=1, help="vJoy device id (default: 1)")
    parser.add_argument("--delay", type=float, default=0.75, help="test step duration in seconds")
    parser.add_argument(
        "--output",
        default="handwheel_aruco_a4.png",
        help="output path for printable A4 ArUco sheet (markers command)",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        if args.command == "status":
            return show_status(args.device)
        if args.command == "markers":
            return run_markers(args.output)
        return run_test(args.device, args.delay)
    except (VJoyError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
