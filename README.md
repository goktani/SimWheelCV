# HandWheel

HandWheel is a Windows desktop application that turns a standard webcam into a
virtual steering wheel. It tracks both hands with MediaPipe, calculates a
steering value from the angle between the palms, recognizes driving gestures,
and sends the resulting controls to games through vJoy.

The project currently includes a live camera preview, hand landmark overlay,
gesture stabilization, manual axis testing, and a native vJoy output adapter.

## Features

- Real-time two-hand tracking with MediaPipe Hand Landmarker
- Low-latency webcam capture at a requested `640x480 / 30 FPS`
- Steering calculated from the angle between both palm centers
- Stable hand identity when the hands cross the vertical axis
- Gesture-based throttle, brake, and coast controls
- Five-frame gesture stabilization to reduce accidental state changes
- Automatic neutral output when two hands are no longer detected
- Live steering, throttle, brake, FPS, gesture, and state indicators
- Direct vJoy integration without a `pyvjoy` dependency
- Manual vJoy axis controls for diagnostics
- Unit tests for control state, steering geometry, gesture priority, and vJoy
  scaling

## Gesture Controls

| Gesture | Control |
| --- | --- |
| Thumb extended | Full throttle |
| Closed fist | Full brake |
| Index finger extended | Coast |

If different gestures are detected at the same time, the priority is:

```text
BRAKE > THROTTLE > COAST
```

Steering is available only while two hands are detected. Losing either hand
returns steering, throttle, and brake to neutral for safety.

## Steering Model

The line between the two palm centers represents the steering wheel angle.
The current response is linear:

| Hand angle | Steering output |
| ---: | ---: |
| `0 degrees` | `0.00` |
| `45 degrees` | `0.60` |
| `60 degrees` | `0.80` |
| `75 degrees` | `1.00` |

Angles greater than `75 degrees` are clamped to full steering. Negative angles
produce equivalent left steering values.

## Requirements

- Windows 10 or Windows 11
- Python 3.11 or newer
- A webcam
- vJoy installed and enabled
- vJoy device 1 configured with the X, Y, and Z axes

The application uses the following mapping:

| vJoy axis | HandWheel control | Axis type |
| --- | --- | --- |
| X | Steering | Centered, `-1.0` to `1.0` |
| Y | Throttle | Normal, `0.0` to `1.0` |
| Z | Brake | Normal, `0.0` to `1.0` |

## Installation

Clone or open the repository, then create a virtual environment from
PowerShell:

```powershell
cd D:\Repos\HandWheel
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e .
```

The MediaPipe hand model must exist at:

```text
models/hand_landmarker.task
```

The model is already included in the current development workspace.

## vJoy Configuration

Open **Configure vJoy** and configure device 1 with:

- X axis enabled
- Y axis enabled
- Z axis enabled
- Device enabled

Open the Windows game controller panel to verify the device:

```powershell
joy.cpl
```

The vJoy interface DLL is expected at:

```text
C:\Program Files\vJoy\x64\vJoyInterface.dll
```

## Running the Application

From PowerShell:

```powershell
cd D:\Repos\HandWheel
.\run_handwheel.ps1
```

If PowerShell blocks local scripts:

```powershell
powershell -ExecutionPolicy Bypass -File D:\Repos\HandWheel\run_handwheel.ps1
```

The camera starts automatically. Click **vJoy'a Baglan** (**Connect to vJoy**)
before starting a game. Camera controls are sent to vJoy only while the device
is connected from the application.

## vJoy Diagnostics

Check whether vJoy device 1 is available:

```powershell
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe -m handwheel.cli status
```

Run a short X/Y/Z axis test:

```powershell
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe -m handwheel.cli test --delay 1
```

Keep the vJoy Monitor or Windows game controller properties open while running
the test. All axes return to neutral when it finishes.

## Tested Games

HandWheel has been tested with:

- EA SPORTS F1 25
- Euro Truck Simulator 2

Other games that support DirectInput controllers may also work, but have not
yet been verified.

## Tests

The test suite does not require an active vJoy device or webcam:

```powershell
$env:PYTHONPATH = "$PWD\src"
$env:MPLCONFIGDIR = "$PWD\.cache\matplotlib"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Project Structure

```text
HandWheel/
|-- models/
|   `-- hand_landmarker.task
|-- src/handwheel/
|   |-- app.py                 # Tkinter GUI and camera pipeline
|   |-- controls.py            # Control frames and gesture stabilization
|   |-- tracking.py            # MediaPipe tracking, gestures, and geometry
|   `-- outputs/
|       |-- base.py            # Output protocol
|       `-- vjoy.py            # Native vJoy DLL adapter
|-- tests/
|-- docs/
|-- pyproject.toml
`-- run_handwheel.ps1
```

## Troubleshooting

### Camera is slow

Close other applications using the webcam. HandWheel requests MJPG capture at
`640x480 / 30 FPS`, but the actual rate depends on the camera and USB link.

### Camera cannot be opened

Check Windows camera privacy permissions and close applications such as Teams,
Discord, OBS, or a browser tab that may own the camera.

### vJoy device is busy

Close other software that has acquired the same vJoy device, then restart
HandWheel. Device 1 must report `free` before the application connects.

### MediaPipe model is missing

Confirm that `models/hand_landmarker.task` exists. Hand tracking cannot start
without this file.

### Gestures change unexpectedly

Keep the palm facing the camera and make each gesture clearly. The classifier
uses finger joint geometry and a short temporal majority filter, but poor
lighting or partial occlusion can still affect recognition.

## Current Status

HandWheel is an early functional prototype. Steering and gesture controls are
usable, but calibration profiles, adjustable sensitivity, analog pedal
gestures, packaged releases, and broader game compatibility still need further
development and testing.

## Open Source and License

HandWheel is an open-source project. The source code may be freely used,
modified, and distributed, including for personal and commercial projects.
