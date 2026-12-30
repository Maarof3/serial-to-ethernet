# Serial-to-Ethernet Bridge (TCP/UDP) for Windows

A desktop GUI app (Python + PySide6) that bridges a serial/COM port to the network,
forwarding raw bytes both ways: **Serial ⇄ TCP Server / TCP Client / UDP**.

## Download Ready-Made Portable `.exe` (No Installation Needed)

- **Direct 1-Click Download:** [**`SerialToEthernetBridge.exe`**](https://github.com/Maarof3/serial-to-ethernet/releases/latest/download/SerialToEthernetBridge.exe) (or view on [**GitHub Releases**](https://github.com/Maarof3/serial-to-ethernet/releases/latest))
- **Single standalone file** — drop `SerialToEthernetBridge.exe` straight onto your Windows 10/11 Desktop or a USB drive and double-click. No Python, no installer, and no extra DLL folders required.

## Features

- **Serial:** finds ports automatically (`COM3 - USB Serial Port`) and has a **Refresh** button.
  - Baud presets 9600–921600, or type any rate between 50 and 4,000,000.
  - Data bits 5/6/7/8; parity None/Even/Odd/Mark/Space; stop bits 1/1.5/2.
  - Flow control: None, RTS/CTS, XON/XOFF or DSR/DTR.
- **Ethernet modes.** Only the fields for the chosen mode are shown.
  - **TCP Server:** bind IP and port. In single-client mode a new client replaces the old one. Multi-client mode broadcasts to all clients, up to a maximum you set.
  - **TCP Client:** remote host and port. Optional auto-reconnect with a retry interval.
  - **UDP:** local bind IP and port, remote target, and an optional *Reply to last sender*.
- **Live status:** a light for the serial side and one for the Ethernet side.
  - Aligned counters for **Serial TX / Serial RX**, **Ethernet TX / Ethernet RX**, and **Dropped** bytes, with a Reset button.
- **Traffic monitor:** ASCII or Hex view, plus Pause and Clear.
  - It keeps at most 2,000 lines and refreshes every 100 ms with a per-update byte limit.
  - Under very heavy traffic it skips display data (and says so) instead of freezing the GUI.
- **Fault tolerance.** Unplugging the USB cable, a port in use, socket resets, a bind conflict or invalid IP/port input all produce a clear message. The bridge then stops cleanly instead of crashing.
- **Settings are saved** to `%LOCALAPPDATA%\SerialToEthernetBridge\config.json` and restored at startup. The log goes to `bridge.log` in the same folder.
- **Single instance:** opening the app a second time brings the existing window to the front.

## Architecture

```
src/serial_bridge/
  config.py            dataclasses, validation, atomic JSON persistence
  serial_transport.py  PySerialTransport (real) + MockSerialTransport (tests)
  network.py           TcpServerEndpoint / TcpClientEndpoint / UdpEndpoint
  engine.py            BridgeEngine: threads + bounded queues + stats
  gui.py               PySide6 MainWindow
  single_instance.py   QLocalServer-based guard
  app.py               entry point (logging, guard, window)
run_app.py             launcher / PyInstaller entry
```

```mermaid
flowchart LR
  S[Serial port] -->|serial-reader thread| QN[(net queue, bounded)]
  QN -->|net-writer thread| N[TCP/UDP endpoint]
  N -->|endpoint recv threads| QS[(serial queue, bounded)]
  QS -->|serial-writer thread| S
  E[BridgeEngine] -. Qt queued signals .-> G[GUI thread]
```

- Serial and socket reads never run on the GUI thread. All I/O happens in daemon worker threads that use short timeouts or `select`, so **Stop** takes effect within about 100 ms.
- The queues are bounded at 1,024 chunks. When one is full, the oldest chunk is dropped and counted under *Dropped*, so memory stays bounded when the other side can't keep up.
- Worker threads report events through Qt signals, which Qt delivers on the GUI thread. The traffic monitor reads from a size-capped buffer that the GUI drains on a timer.

## Run from source

You need Python 3.11 or newer.

```powershell
py -3 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
python run_app.py            # or: python -m serial_bridge.app (with src on PYTHONPATH)
```

## Build the Windows `.exe` from Source

Double-click **`build.bat`** in File Explorer (which builds the single-file `.exe`, creates the Desktop shortcut, launches the app, and keeps the console window open until you press a key), or run from PowerShell:

```powershell
.\build.ps1
# options: -Clean (fresh venv), -SkipTests, -OneDir, -Launch, -CreateShortcut, -SmokeTest, -Python <path>
```

`build.ps1` does the following:

1. Creates or reuses `.venv` and installs `requirements-dev.txt`.
2. Runs the test suite.
3. Runs PyInstaller with `--windowed --onefile --icon assets\icon.ico --name SerialToEthernetBridge` (pass `-OneDir` if you prefer a folder build).
4. Optionally creates the Desktop shortcut (`-CreateShortcut`), launches the app (`-Launch`), or runs an 8-second startup check and closes it (`-SmokeTest`, used in CI).

The output is a single standalone file: `dist\SerialToEthernetBridge.exe`. Copy that single `.exe` anywhere (Desktop, USB stick, or another Windows PC without Python installed) and double-click to launch.

### Desktop shortcut

You can copy `dist\SerialToEthernetBridge.exe` straight onto your Desktop, or create a shortcut via **`build.bat`**, double-clicking **`create_desktop_shortcut.bat`**, or running:

```powershell
.\scripts\create_desktop_shortcut.ps1
```

> If PowerShell scripts are blocked, run `powershell -ExecutionPolicy Bypass -File .\build.ps1`.

GitHub Actions (`.github/workflows/ci.yml`) runs the tests on Windows and Linux, builds and smoke-tests the single-file `SerialToEthernetBridge.exe` on `windows-latest`, and automatically publishes it to [**GitHub Releases**](https://github.com/Maarof3/serial-to-ethernet/releases/latest).

## Tests

```powershell
pytest -v
```

The suite (`tests/`) uses an in-memory serial mock plus real loopback sockets. It covers:

- **Config:** serialization and deserialization, handling of corrupt files, and validation (bad ports, IPs and hosts, out-of-range values). Also checks that the path is under `%LOCALAPPDATA%`.
- **Serial ⇄ TCP Server:** both directions, large binary payloads, client reconnect, multi-client broadcast and the max-clients limit.
- **Serial ⇄ TCP Client:** both directions, the server dropping and auto-reconnect, starting before the server exists, and the no-reconnect error.
- **Serial ⇄ UDP:** unicast, reply-to-last-sender, and reply-only mode.
- **Errors:** serial open failure, nonexistent COM port, TCP/UDP port in use, cable unplug mid-stream, write failure, client RST, and repeated start/stop.
  - Every test checks that **no threads are left running**.
- **GUI smoke tests** (headless, `QT_QPA_PLATFORM=offscreen`): saving and restoring settings, rejecting invalid input, and an end-to-end bridge run through the window.

## Testing with hardware or virtual COM ports (com0com)

1. Install [com0com](https://sourceforge.net/projects/com0com/) and create a pair, for example `COM10 ⇄ COM11`.
2. In the bridge, choose **COM10**, 115200 8N1, mode **TCP Server**, port 5000, then press **Start**.
3. Open COM11 in a terminal program (PuTTY, RealTerm, Tera Term) at 115200 8N1.
4. Connect to the bridge over the network: `ncat 127.0.0.1 5000`, or PuTTY in *Raw* mode to `127.0.0.1:5000`.
5. Text you type on either side should appear on the other. Turn on **Hex view** to check binary data.
6. To test UDP, use `ncat -u` and point the bridge's remote target at the ncat listener.
7. To test fault handling, delete the com0com pair or unplug a real USB-serial adapter while data is flowing. The bridge should stop and show a clear error message.

With real hardware, connect the device to a USB-serial adapter and repeat the steps with the adapter's COM port.
