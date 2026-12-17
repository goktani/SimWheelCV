from __future__ import annotations

import ctypes
import os
from enum import IntEnum
from pathlib import Path
from types import TracebackType

from handwheel.controls import ControlFrame, NEUTRAL_FRAME, clamp


class VJoyError(RuntimeError):
    pass


class VJoyStatus(IntEnum):
    OWN = 0
    FREE = 1
    BUSY = 2
    MISSING = 3
    UNKNOWN = 4


class HidUsage(IntEnum):
    X = 0x30
    Y = 0x31
    Z = 0x32
    RX = 0x33


REQUIRED_AXES = (HidUsage.X, HidUsage.Y, HidUsage.Z)


class VJoyDevice:
    DEFAULT_DLL_PATH = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "vJoy" / "x64" / "vJoyInterface.dll"

    def __init__(self, device_id: int = 1, dll_path: str | Path | None = None) -> None:
        if not 1 <= device_id <= 16:
            raise ValueError("vJoy device id must be between 1 and 16")

        self.device_id = device_id
        self.dll_path = Path(dll_path) if dll_path else self.DEFAULT_DLL_PATH
        self._dll: ctypes.WinDLL | None = None
        self._opened = False
        self._axis_ranges: dict[HidUsage, tuple[int, int]] = {}
        self.button_count: int = 0

    @property
    def has_rx_axis(self) -> bool:
        return HidUsage.RX in self._axis_ranges

    def _load(self) -> ctypes.WinDLL:
        if os.name != "nt":
            raise VJoyError("vJoy output is only available on Windows")
        if not self.dll_path.exists():
            raise VJoyError(f"vJoy interface DLL was not found: {self.dll_path}")

        try:
            dll = ctypes.WinDLL(str(self.dll_path))
        except OSError as exc:
            raise VJoyError(f"Could not load vJoy interface DLL: {exc}") from exc

        dll.vJoyEnabled.argtypes = []
        dll.vJoyEnabled.restype = ctypes.c_bool
        dll.GetVJDStatus.argtypes = [ctypes.c_uint]
        dll.GetVJDStatus.restype = ctypes.c_int
        dll.AcquireVJD.argtypes = [ctypes.c_uint]
        dll.AcquireVJD.restype = ctypes.c_bool
        dll.RelinquishVJD.argtypes = [ctypes.c_uint]
        dll.RelinquishVJD.restype = None
        dll.ResetVJD.argtypes = [ctypes.c_uint]
        dll.ResetVJD.restype = ctypes.c_bool
        dll.GetVJDAxisExist.argtypes = [ctypes.c_uint, ctypes.c_uint]
        dll.GetVJDAxisExist.restype = ctypes.c_bool
        dll.GetVJDAxisMin.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_long)]
        dll.GetVJDAxisMin.restype = ctypes.c_bool
        dll.GetVJDAxisMax.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_long)]
        dll.GetVJDAxisMax.restype = ctypes.c_bool
        dll.SetAxis.argtypes = [ctypes.c_long, ctypes.c_uint, ctypes.c_uint]
        dll.SetAxis.restype = ctypes.c_bool
        dll.GetVJDButtonNumber.argtypes = [ctypes.c_uint]
        dll.GetVJDButtonNumber.restype = ctypes.c_int
        dll.SetBtn.argtypes = [ctypes.c_bool, ctypes.c_uint, ctypes.c_ubyte]
        dll.SetBtn.restype = ctypes.c_bool
        return dll

    def status(self) -> VJoyStatus:
        dll = self._dll or self._load()
        if not dll.vJoyEnabled():
            raise VJoyError("vJoy driver is installed but disabled")
        try:
            return VJoyStatus(dll.GetVJDStatus(self.device_id))
        except ValueError:
            return VJoyStatus.UNKNOWN

    def open(self) -> None:
        if self._opened:
            return

        self._dll = self._load()
        status = self.status()
        if status not in (VJoyStatus.FREE, VJoyStatus.OWN):
            raise VJoyError(f"vJoy device {self.device_id} is not available: {status.name.lower()}")
        if status == VJoyStatus.FREE and not self._dll.AcquireVJD(self.device_id):
            raise VJoyError(f"Could not acquire vJoy device {self.device_id}")

        try:
            for axis in REQUIRED_AXES:
                if not self._dll.GetVJDAxisExist(self.device_id, axis):
                    raise VJoyError(f"vJoy device {self.device_id} does not expose the {axis.name} axis")
                self._axis_ranges[axis] = self._read_axis_range(axis)
            if self._dll.GetVJDAxisExist(self.device_id, HidUsage.RX):
                self._axis_ranges[HidUsage.RX] = self._read_axis_range(HidUsage.RX)
            button_count = int(self._dll.GetVJDButtonNumber(self.device_id))
            self.button_count = max(0, button_count)
            self._opened = True
            self.write(NEUTRAL_FRAME)
        except Exception:
            self._dll.RelinquishVJD(self.device_id)
            self._dll = None
            self.button_count = 0
            raise

    def _read_axis_range(self, axis: HidUsage) -> tuple[int, int]:
        assert self._dll is not None
        minimum = ctypes.c_long()
        maximum = ctypes.c_long()
        if not self._dll.GetVJDAxisMin(self.device_id, axis, ctypes.byref(minimum)):
            raise VJoyError(f"Could not read minimum value for {axis.name} axis")
        if not self._dll.GetVJDAxisMax(self.device_id, axis, ctypes.byref(maximum)):
            raise VJoyError(f"Could not read maximum value for {axis.name} axis")
        return minimum.value, maximum.value

    @staticmethod
    def scale_axis(value: float, minimum: int, maximum: int, *, centered: bool) -> int:
        if maximum <= minimum:
            raise ValueError("axis maximum must be greater than minimum")
        normalized = (clamp(value, -1.0, 1.0) + 1.0) / 2.0 if centered else clamp(value, 0.0, 1.0)
        return round(minimum + normalized * (maximum - minimum))

    def _set_axis(self, axis: HidUsage, value: float, *, centered: bool) -> None:
        if not self._opened or self._dll is None:
            raise VJoyError("vJoy device is not open")
        minimum, maximum = self._axis_ranges[axis]
        raw_value = self.scale_axis(value, minimum, maximum, centered=centered)
        if not self._dll.SetAxis(raw_value, self.device_id, axis):
            raise VJoyError(f"Could not write {axis.name} axis")

    def write(self, frame: ControlFrame) -> None:
        self._set_axis(HidUsage.X, frame.steering, centered=True)
        self._set_axis(HidUsage.Y, frame.throttle, centered=False)
        self._set_axis(HidUsage.Z, frame.brake, centered=False)
        if HidUsage.RX in self._axis_ranges:
            self._set_axis(HidUsage.RX, frame.look_x, centered=True)
        if self._dll is not None and self.button_count > 0:
            max_buttons = min(self.button_count, len(frame.buttons))
            for idx in range(max_buttons):
                self._dll.SetBtn(bool(frame.buttons[idx]), self.device_id, idx + 1)
            for idx in range(max_buttons, min(self.button_count, 8)):
                self._dll.SetBtn(False, self.device_id, idx + 1)

    def close(self) -> None:
        if not self._opened or self._dll is None:
            return
        try:
            self.write(NEUTRAL_FRAME)
            self._dll.ResetVJD(self.device_id)
        finally:
            self._dll.RelinquishVJD(self.device_id)
            self._opened = False
            self._dll = None
            self._axis_ranges.clear()
            self.button_count = 0

    def __enter__(self) -> VJoyDevice:
        self.open()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

