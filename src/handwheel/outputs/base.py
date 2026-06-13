from __future__ import annotations

from typing import Protocol

from handwheel.controls import ControlFrame


class ControlOutput(Protocol):
    def open(self) -> None: ...

    def write(self, frame: ControlFrame) -> None: ...

    def close(self) -> None: ...

