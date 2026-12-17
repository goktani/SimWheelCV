# FoamWheel (Webcam & ArUco Virtual Steering Wheel for ETS 2 & Sim Racing)

**FoamWheel** turns a standard webcam and a lightweight circular foam/cardboard disk into a low-latency virtual steering wheel for Windows games via **vJoy** — tailored especially for **Euro Truck Simulator 2 (ETS 2)** and racing sims like **F1**.

It supports both **ArUco Foam Wheel tracking** (single- or two-handed, multi-turn up to `±450°`) and **MediaPipe two-hand tracking**, plus **Hybrid Cab Gestures** (Cruise Control, Horn, Turn Signals, Wipers) and **zero-dependency Head Look Tracking** (`vJoy RX` axis) for looking left and right at intersections.

> **Attribution & Inspiration:** This project is built upon and inspired by the open-source [HandWheel](https://github.com/enesmuzaffer22/HandWheel) project by [@enesmuzaffer22](https://github.com/enesmuzaffer22), extended with ArUco physical wheel tracking, multi-turn angle unwrapping, ETS 2 driving profiles, smooth pedal ramping, hybrid hand-gesture cab buttons, head-look tracking, and a printable A4 marker sheet.

---

## Features

- **Dual Tracking Modes (switchable live in the UI):**
  - **Foam Wheel Mode (ArUco `DICT_4X4_50`):** Tracks a printed `90×90 mm` center marker (`ID 0`) on any 25–32 cm foam/cardboard disk. Works one-handed or two-handed with continuous multi-turn rotation (`±90°` to `±450°`).
  - **Hand Tracking Mode (MediaPipe):** Real-time two-hand steering and gesture control with no physical prop required.
- **ETS 2 & F1 Driving Profiles:**
  - **ETS 2 (Truck):** `±360°` (adjustable up to `±450°` / 900° lock-to-lock), `4.0°` deadzone, `0.45` smoothing, `1.50` curve, and `0.40 s` smooth throttle/brake ramp.
  - **F1 / Racing:** `±180°`, `2.0°` deadzone, `0.25` smoothing, `1.20` curve, instant pedal response.
- **Steering Signal Conditioning:**
  - Adjustable steering range, deadzone, non-linear sensitivity curve, EMA smoothing, one-click center calibration (**Merkezi Sifirla**), and a `200 ms` tracking-loss grace period with smooth neutral decay.
- **Optional Thumb-Covered Pedal Markers (ArUco):**
  - Left thumb covers `ID 1` → **Brake**; right thumb covers `ID 2` → **Throttle**.
  - Automatic safety arming (each pedal activates only after the camera sees it once) + UI toggle for steering-only mode when using keyboard or physical pedals.
- **Hybrid Mode (ArUco Wheel + Free-Hand Cab Gestures → vJoy Buttons 1–5):**
  - Steer with one hand on the foam wheel and trigger ETS 2 cab controls with the other hand:
    - ✌️ **Peace sign (2 fingers):** `Button 1` — Cruise Control
    - ✋ **Open palm (4–5 fingers):** `Button 2` — Horn / High-beam flash (hold)
    - 👈 **Index pointing left:** `Button 3` — Left Turn Signal
    - 👉 **Index pointing right:** `Button 4` — Right Turn Signal
    - 🤟 **3 fingers:** `Button 5` — Wipers / Hazards
- **Head Look Tracking (`vJoy RX`):**
  - Uses OpenCV's built-in face cascade (no extra model download) to look left/right inside the truck cabin at intersections.
- **Ready-to-Print A4 ArUco Marker Sheet:**
  - Included in `assets/handwheel_aruco_a4.html` (exact-mm vector SVG) and `assets/handwheel_aruco_a4.png` (300 DPI), or regenerate anytime via CLI or GUI.
- **Native Windows vJoy Output:**
  - Direct `ctypes` integration with `vJoyInterface.dll` (no `pyvjoy` dependency).

---

## Requirements

- Windows 10 or Windows 11
- Python 3.11 or newer
- A standard webcam
- [vJoy](https://github.com/shauleiz/vJoy) installed and enabled

---

## vJoy Configuration

Open **Configure vJoy** and configure **Device 1** as follows:

| Setting | Required / Optional | Purpose |
| --- | --- | --- |
| **X Axis** | Required | Steering (`-1.0` to `+1.0`) |
| **Y Axis** | Required | Throttle (`0.0` to `1.0`) |
| **Z Axis** | Required | Brake (`0.0` to `1.0`) |
| **RX Axis** | Optional (Recommended for ETS 2) | Head Look Left/Right (`-1.0` to `+1.0`) |
| **Number of Buttons: `8`** | Optional (Recommended for ETS 2) | Hybrid Cab Gestures (`Buttons 1–5`) |

Verify the virtual controller in Windows with `Win + R` → `joy.cpl`.
The DLL is expected at `C:\Program Files\vJoy\x64\vJoyInterface.dll`.

---

## Foam Wheel Setup (ArUco)

1. Open `assets/handwheel_aruco_a4.html` in Chrome/Edge (or print `assets/handwheel_aruco_a4.png`) at **100% (Actual Size)** on **matte A4 paper** with **Margins: None**.
2. Verify the `50 mm` scale bar at the bottom with a ruler.
3. Cut along the dashed lines (keep the white border around each marker) and **do not cover markers with glossy tape**.
4. Tape **ID 0 (`90×90 mm`)** to the center of a lightweight 25–32 cm foam or cardboard disk with `^ UST / TOP ^` pointing up.
5. *(Optional)* Tape **ID 1 (`38×38 mm`)** near your left thumb for Brake and **ID 2 (`38×38 mm`)** near your right thumb for Throttle.

---

## Installation & Running

```powershell
git clone https://github.com/<your-username>/<your-repo-name>.git
cd <your-repo-name>

py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e .
```

Start the desktop app:

```powershell
.\run_handwheel.ps1
```

*(If PowerShell blocks local scripts: `powershell -ExecutionPolicy Bypass -File .\run_handwheel.ps1`)*

1. Select **Kopuk Direksiyon (ArUco)** and the **ETS 2 (Tir)** profile.
2. Hold your wheel straight, look at the monitor, and click **Merkezi Sifirla** (Calibrate Center).
3. Click **vJoy'a Baglan** (Connect to vJoy) before launching your game.

### ETS 2 In-Game Bindings

- **Steering Axis:** `vJoy X`
- **Acceleration Axis:** `vJoy Y`
- **Brake Axis:** `vJoy Z`
- **Look Left–Right Axis:** `vJoy RX`
- **Keys & Buttons:** Cruise Control → `Button 1`, Horn → `Button 2`, Left Indicator → `Button 3`, Right Indicator → `Button 4`, Wipers/Hazards → `Button 5`

---

## CLI Utilities & Tests

```powershell
$env:PYTHONPATH = "$PWD\src"

# Check vJoy status
.\.venv\Scripts\python.exe -m handwheel.cli status

# Run X/Y/Z axis sweep test
.\.venv\Scripts\python.exe -m handwheel.cli test --delay 1

# Regenerate printable A4 ArUco marker sheet
.\.venv\Scripts\python.exe -m handwheel.cli markers

# Run unit tests (no webcam or vJoy required)
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

---

## Credits & License

- Original inspiration and base project: **[enesmuzaffer22/HandWheel](https://github.com/enesmuzaffer22/HandWheel)** (open-source, freely usable, modifiable, and distributable).
- You are free to use, modify, and share this project for personal or commercial purposes.
