<p align="center"><img src="docs/banner.png" alt="ESP32 Orb: USB video and clock viewer"></p>

<p align="center"><b>English</b> · <a href="README.es.md">Español</a></p>

**ESP32 Orb** turns a small round ESP32-S3 touch screen into a live display for your desk.
A Windows app streams your videos, GIFs, images and custom clocks to it over a single USB
cable. No WiFi, no SD card, no cloud.

- **Live video** at up to 25 fps on a 240×240 round screen
- **Touch gestures:** swipe to change video or clock, double tap to switch between them
- **Video editor:** frame-accurate loops, circular framing, speed and blur
- **Clock editor:** hands, digits, dates, rings and text over a color, image or video
- **Lives in the tray:** starts with Windows and stays out of the way
- **English and Spanish**, switchable at any time

## Screenshots

| Gallery | Clocks |
|---|---|
| ![Gallery of videos and images](docs/gallery.png) | ![Gallery of clocks](docs/clocks.png) |

| Video editor | Clock editor |
|---|---|
| ![Video editor with loop, framing and blur](docs/video-editor.png) | ![Clock editor](docs/clock-editor.png) |

| Tray panel | Gesture settings |
|---|---|
| ![Quick panel opened from the tray](docs/panel.png) | ![Gesture settings](docs/gestures.png) |

## What you need

- A **Spotpear ESP32-S3 1.28 BOX** (GC9A01 240×240 display, CST816 touch, 16 MB flash,
  8 MB PSRAM). This is the only board it has been tested on. For a similar one, change the
  pins in [`pantalla.h`](firmware/src/pantalla.h) and [`main.cpp`](firmware/src/main.cpp).
- Windows with Python 3.11 or later
- [`ffmpeg`](https://ffmpeg.org/) in your `PATH`

## Install

Clone the repository, open PowerShell in its folder and run these one by one:

```powershell
python -m venv .venv
```

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Flash the board

> [!WARNING]
> This replaces the firmware that came with your board. To be able to go back, save a copy of
> the whole flash first with [esptool](https://github.com/espressif/esptool). Keep that copy
> private: it may contain your WiFi password.

```powershell
.\.venv\Scripts\pio.exe run -d firmware -t upload
```

Then upload the fallback loop, which plays whenever the PC is not sending anything:

```powershell
.\.venv\Scripts\pio.exe run -d firmware -t uploadfs
```

### Create the shortcuts

This adds one to the desktop and one to the Windows startup folder:

```powershell
.\.venv\Scripts\python.exe herramientas\app.pyw --instalar
```

Open **ESP32 Orb** from the desktop. The language selector is at the top right.

## Using it

| On the screen | What it does |
|---|---|
| Swipe left / right | Next / previous video or clock |
| Swipe up / down | The same, if you choose that direction in **Gesture settings** |
| Double tap, or the BOOT button | Switches between video and clock |

- **On my screen** is the set of videos you swipe through. Press **+** on a thumbnail to add
  it and drag to reorder.
- **Double-click** a video or a clock to edit it. Each one keeps its own settings.
- **Switch with a double tap** can be turned off to keep the screen fixed on one mode.
- Closing the window only hides it. To exit, right-click the tray icon and choose **Quit**.
- Videos are not copied: if you move a file, add it again.

In the video editor: `Space` plays, `←` `→` move one frame (ten with `Shift`), `I` and `O` set
the start and end of the loop, `Ctrl+S` saves.

## How it works

```mermaid
flowchart LR
    A[Video, GIF, image<br>or clock] --> B[PC app<br>ffmpeg + Qt]
    B -- "240×240 JPEG frames" --> C[ESP32-S3]
    C -- "frame confirmations, gestures" --> B
    C --> D[Round display]
```

The PC does the heavy work: it trims, crops, blurs and draws, then sends ready-made JPEG frames
over USB. The board confirms each one, so the app never sends faster than it can show them.
After 1.5 seconds without a signal, the board falls back to its own loop or a simple clock.

Measured over USB: 25 fps with simple video, 20–23 fps with very detailed video.

| Folder | Contents |
|---|---|
| [`firmware/`](firmware) | Board firmware (PlatformIO, Arduino, LovyanGFX, JPEGDEC) |
| [`herramientas/`](herramientas) | Windows app (Python, PySide6) |

The USB protocol is documented at the top of [`main.cpp`](firmware/src/main.cpp). Code comments
and the command-line tool are in Spanish.

## Troubleshooting

- **“USB is in use by another program”:** only one program can use the board at a time. Close
  serial monitors, and quit ESP32 Orb before flashing.
- **The app does not start or misbehaves:** errors are saved in `datos/errores.log`.
- **A gesture is not detected:** open **Gesture settings**, which shows live what the board sees.
- **To use your own fallback loop:** delete `firmware\data\prueba.mjpeg`, convert a video with
  the command below and run `uploadfs` again. There is room for about 12 MB.

```powershell
.\herramientas\convertir-video.ps1 "C:\path\video.mp4" firmware\data\loop.mjpeg
```

The microSD slot is supported as an alternative source for that loop, but it is untested.

## License

[MIT](LICENSE) © 2026 Jim Segovia
