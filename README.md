# Serial-to-Ethernet Bridge

Desktop GUI application (Python / PySide6) for bridging a Windows serial COM port to TCP or UDP over Ethernet, forwarding raw bytes in both directions.

## Download

A standalone portable Windows executable is published on [GitHub Releases](https://github.com/Maarof3/serial-to-ethernet/releases/latest):

- [`SerialToEthernetBridge.exe`](https://github.com/Maarof3/serial-to-ethernet/releases/latest/download/SerialToEthernetBridge.exe) — single-file build for Windows 10/11 (x64), no Python installation required.

## Features

- **Serial port configuration**
  - Automatic port enumeration (`COM3 - USB Serial Port`) with on-demand **Refresh**.
  - Standard baud presets (9600 to 921600) or any custom baudrate up to 4,000,000.
  - Data bits (5, 6, 7, 8), parity (None, Even, Odd, Mark, Space), stop bits (1, 1.5, 2), and flow control (None, RTS/CTS, XON/XOFF, DSR/DTR).
- **Network modes**
  - **TCP Server:** configurable bind IP and port, single-client replacement or multi-client broadcast with a client cap.
  - **TCP Client:** remote host/IP and port, optional auto-reconnect with configurable retry interval.
  - **UDP:** local bind IP/port, remote target host/port, and optional *Reply to last sender* mode.
- **Monitoring and status**
  - Live connection state indicators for both serial and Ethernet sides.
  - Separate **Serial TX / Serial RX**, **Ethernet TX / Ethernet RX**, and **Dropped** byte counters with reset.
  - Optional traffic view (ASCII or Hex, Pause, Clear) backed by a 2,000-line ring buffer and 100 ms rate-limited updates so high-throughput streams do not stall the UI.
- **Desktop integration**
  - Settings and logs stored under `%LOCALAPPDATA%\SerialToEthernetBridge\` (`config.json` and `bridge.log`).
  - Single-instance lock (`QLocalServer`) that focuses the running window instead of opening duplicates.
  - Clean recovery on USB-serial unplug, port-in-use conflicts, and socket resets.

## Project Layout

```text
src/serial_bridge/
  config.py            configuration model, validation, atomic JSON load/save
  serial_transport.py  pyserial transport + in-memory mock transport for tests
  network.py           TCP server, TCP client, and UDP socket endpoints
  engine.py            worker threads, bounded forwarding queues, byte counters
  gui.py               PySide6 main window
  icon.py              vector application icon and .ico writer
  single_instance.py   per-user single-instance guard
  app.py               application bootstrap and logging
run_app.py             source launcher / PyInstaller entry point
tests/                 pytest suite
```

All blocking serial and socket operations run on dedicated daemon worker threads using short poll timeouts and bounded queues (1,024 chunks). Worker events cross into the GUI exclusively via queued Qt signals.

## Running from Source

Requires Python 3.11+.

```powershell
py -3 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
python run_app.py
```

## Building the Windows Executable

Double-click `build.bat` in Explorer, or run from PowerShell:

```powershell
.\build.ps1
# optional flags: -Clean, -SkipTests, -OneDir, -Launch, -CreateShortcut, -SmokeTest, -Python <exe>
```

`build.ps1` sets up `.venv`, runs `pytest`, and packages `dist\SerialToEthernetBridge.exe` with PyInstaller (`--windowed --onefile`). Pass `-OneDir` if you prefer a folder build.

To create a Desktop shortcut manually:

```powershell
.\scripts\create_desktop_shortcut.ps1
```

(or double-click `create_desktop_shortcut.bat`).

## Running Tests

```powershell
pytest -v
```

The test suite covers configuration validation and persistence, bidirectional TCP server/client and UDP forwarding, reconnect and cable-unplug recovery, thread cleanup verification, and headless Qt GUI smoke tests.

### Testing with Virtual or Hardware COM Ports

1. Create a virtual null-modem pair with [com0com](https://sourceforge.net/projects/com0com/) (for example `COM10` <-> `COM11`), or connect a serial device through a USB-to-Serial adapter.
2. Open one port in `SerialToEthernetBridge.exe`, configure TCP Server, TCP Client, or UDP, and click **Start**.
3. Connect to the network side with `ncat`, PuTTY (Raw), or Hercules SETUP utility and send data in both directions.

## Author

**mmaarof**

## License

Copyright (C) 2026 mmaarof.

This program is free software: you can redistribute it and/or modify it under the terms of the **GNU General Public License** as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version. See [LICENSE](LICENSE) for the full text.
