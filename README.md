# HandWheel

HandWheel converts webcam hand tracking into steering, throttle, and brake
controls. The first development slice provides a tested control model and a
Windows vJoy output adapter.

## Requirements

- Windows 10 or 11
- Python 3.11 or newer
- vJoy installed with a configured device

Configure vJoy device 1 with the X, Y, and Z axes enabled. X is steering, Y is
throttle, and Z is brake.

## Setup

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e .
```

## Start the application

From PowerShell, run:

```powershell
cd D:\Repos\HandWheel
.\run_handwheel.ps1
```

The GUI opens the default webcam automatically and provides vJoy status,
connection controls, and live manual steering, throttle, and brake tests.

Check the driver and configured device without moving any axes:

```powershell
handwheel-vjoy status
```

Exercise each axis after opening Windows' Game Controllers panel:

```powershell
handwheel-vjoy test
```

The test command acquires vJoy device 1, performs a short steering and pedal
test, then returns every axis to neutral.

## Tests

The current tests use Python's standard library and do not require vJoy:

```powershell
python -m unittest discover -s tests -v
```
