from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from handwheel.aruco_tracking import (
    ARUCO_DICT_ID,
    BRAKE_MARKER_ID,
    CENTER_MARKER_ID,
    THROTTLE_MARKER_ID,
)


A4_DPI = 300
A4_WIDTH_PX = 2480   # 210 mm at 300 DPI
A4_HEIGHT_PX = 3508  # 297 mm at 300 DPI


def _mm_to_px(millimeters: float, dpi: int = A4_DPI) -> int:
    return round(millimeters * dpi / 25.4)


def _draw_cut_box(canvas: np.ndarray, x1: int, y1: int, x2: int, y2: int) -> None:
    color = (170, 170, 170)
    dash = 24
    gap = 18
    for x in range(x1, x2, dash + gap):
        cv2.line(canvas, (x, y1), (min(x + dash, x2), y1), color, 3)
        cv2.line(canvas, (x, y2), (min(x + dash, x2), y2), color, 3)
    for y in range(y1, y2, dash + gap):
        cv2.line(canvas, (x1, y), (x1, min(y + dash, y2)), color, 3)
        cv2.line(canvas, (x2, y), (x2, min(y + dash, y2)), color, 3)


def _place_marker(
    canvas: np.ndarray,
    dictionary,
    marker_id: int,
    center_x: int,
    top_y: int,
    marker_mm: float,
    margin_mm: float,
    title: str,
    subtitle: str,
    *,
    show_top_arrow: bool = False,
) -> int:
    marker_px = _mm_to_px(marker_mm)
    margin_px = _mm_to_px(margin_mm)
    box_size = marker_px + 2 * margin_px

    box_x1 = center_x - box_size // 2
    box_y1 = top_y
    box_x2 = box_x1 + box_size
    box_y2 = box_y1 + box_size

    _draw_cut_box(canvas, box_x1, box_y1, box_x2, box_y2)

    marker_gray = cv2.aruco.generateImageMarker(dictionary, marker_id, marker_px)
    marker_rgb = cv2.cvtColor(marker_gray, cv2.COLOR_GRAY2RGB)

    mx1 = box_x1 + margin_px
    my1 = box_y1 + margin_px
    canvas[my1 : my1 + marker_px, mx1 : mx1 + marker_px] = marker_rgb

    if show_top_arrow:
        arrow_y = box_y1 + margin_px // 2 + 12
        cv2.putText(
            canvas,
            "^ UST / TOP ^",
            (center_x - 190, arrow_y),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.4,
            (40, 40, 40),
            4,
            cv2.LINE_AA,
        )

    cv2.putText(
        canvas,
        title,
        (box_x1, box_y2 + 62),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.2,
        (20, 20, 20),
        3,
        cv2.LINE_AA,
    )
    cv2.putText(
        canvas,
        subtitle,
        (box_x1, box_y2 + 114),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.95,
        (90, 90, 90),
        2,
        cv2.LINE_AA,
    )
    return box_y2 + 150


def generate_marker_sheet(output_path: str | Path = "assets/handwheel_aruco_a4.png") -> Path:
    """Create a 300-DPI A4 printable PNG sheet with center wheel + thumb brake/throttle markers."""

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    canvas = np.full((A4_HEIGHT_PX, A4_WIDTH_PX, 3), 255, dtype=np.uint8)
    dictionary = cv2.aruco.getPredefinedDictionary(ARUCO_DICT_ID)

    cv2.putText(
        canvas,
        "HANDWHEEL - KOPUK DIREKSIYON ARUCO SABLONU (A4 / 100% OLCEK)",
        (140, 150),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.55,
        (20, 20, 20),
        4,
        cv2.LINE_AA,
    )
    cv2.putText(
        canvas,
        "DICT_4X4_50  |  Mat A4 kagida %100 olcekte yazdirin  |  Uzerini parlak bantla kaplamayin",
        (140, 215),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.0,
        (80, 80, 80),
        2,
        cv2.LINE_AA,
    )

    next_y = _place_marker(
        canvas,
        dictionary,
        CENTER_MARKER_ID,
        center_x=A4_WIDTH_PX // 2,
        top_y=290,
        marker_mm=90.0,
        margin_mm=20.0,
        title="ID 0 - MERKEZ DIREKSIYON (90x90 mm)",
        subtitle="Kopuk dairenin tam ortasina 'UST / TOP' yukari bakacak sekilde yapistirin.",
        show_top_arrow=True,
    )

    thumb_y = next_y + 110
    _place_marker(
        canvas,
        dictionary,
        BRAKE_MARKER_ID,
        center_x=A4_WIDTH_PX // 4 + 60,
        top_y=thumb_y,
        marker_mm=38.0,
        margin_mm=14.0,
        title="ID 1 - SOL BASPARMAK (FREN)",
        subtitle="Basparmakla kapatinca FREN yapar.",
    )
    _place_marker(
        canvas,
        dictionary,
        THROTTLE_MARKER_ID,
        center_x=(3 * A4_WIDTH_PX) // 4 - 60,
        top_y=thumb_y,
        marker_mm=38.0,
        margin_mm=14.0,
        title="ID 2 - SAG BASPARMAK (GAZ)",
        subtitle="Basparmakla kapatinca GAZ verir.",
    )

    notes_y = thumb_y + _mm_to_px(38.0 + 28.0) + 270
    notes = (
        "KURULUM NOTLARI:",
        "1. Kesikli cizgilerden kesin (beyaz kenar boslugu etiket etrafinda mutlaka kalsin).",
        "2. ID 0 etiketini 25-32 cm capindaki kopuk/mukavva dairenin tam ortasina yapistirin.",
        "3. Istege bagli: ID 1 (sol) ve ID 2 (sag) etiketlerini basparmaklarinizin rahatca kapatabilecegi",
        "   yerlere yapistirin. Gaz/freni klavye veya pedaldan kullanacaksaniz ID 1 ve ID 2 gerekmez.",
        "4. Uygulamada 'Kopuk Direksiyon (ArUco)' modunu secip 'Merkezi Sifirla' tusuna basin.",
    )
    for idx, line in enumerate(notes):
        cv2.putText(
            canvas,
            line,
            (150, notes_y + idx * 62),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.0 if idx == 0 else 0.9,
            (25, 25, 25) if idx == 0 else (70, 70, 70),
            3 if idx == 0 else 2,
            cv2.LINE_AA,
        )

    Image.fromarray(canvas).save(output, dpi=(A4_DPI, A4_DPI))
    return output
