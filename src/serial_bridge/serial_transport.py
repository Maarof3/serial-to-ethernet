"""Serial transports: a real pyserial-backed one and an in-memory mock."""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass

import serial
import serial.tools.list_ports

from .config import SerialConfig


class SerialTransportError(Exception):
    """Raised for any serial open/read/write failure."""


@dataclass
class PortInfo:
    device: str
    description: str

    @property
    def label(self) -> str:
        if self.description and self.description != self.device and self.description != "n/a":
            return f"{self.device} - {self.description}"
        return self.device


def list_serial_ports() -> list[PortInfo]:
    try:
        ports = serial.tools.list_ports.comports()
    except Exception:  # noqa: BLE001 - enumeration must never crash the UI
        return []
    infos = [PortInfo(p.device, p.description or "") for p in ports]

    def key(p: PortInfo):
        digits = "".join(c for c in p.device if c.isdigit())
        return (p.device.rstrip("0123456789"), int(digits) if digits else 0)

    return sorted(infos, key=key)


_PARITY = {
    "None": serial.PARITY_NONE, "Even": serial.PARITY_EVEN, "Odd": serial.PARITY_ODD,
    "Mark": serial.PARITY_MARK, "Space": serial.PARITY_SPACE,
}
_STOPBITS = {1.0: serial.STOPBITS_ONE, 1.5: serial.STOPBITS_ONE_POINT_FIVE,
             2.0: serial.STOPBITS_TWO}


class SerialTransport:
    """Interface used by the bridge engine."""

    name = ""

    def open(self) -> None: ...
    def read(self) -> bytes: ...  # must return within ~50 ms
    def write(self, data: bytes) -> None: ...
    def close(self) -> None: ...


class PySerialTransport(SerialTransport):
    READ_TIMEOUT = 0.02

    def __init__(self, cfg: SerialConfig):
        self.cfg = cfg
        self.name = cfg.port
        self._ser: serial.Serial | None = None

    def open(self) -> None:
        c = self.cfg
        try:
            self._ser = serial.Serial(
                port=c.port, baudrate=c.baudrate, bytesize=c.bytesize,
                parity=_PARITY[c.parity], stopbits=_STOPBITS[float(c.stopbits)],
                rtscts=c.flow_control == "RTS/CTS",
                xonxoff=c.flow_control == "XON/XOFF",
                dsrdtr=c.flow_control == "DSR/DTR",
                timeout=self.READ_TIMEOUT, write_timeout=2.0,
            )
        except (serial.SerialException, ValueError, OSError) as exc:
            msg = str(exc)
            if "PermissionError" in msg or "Access is denied" in msg or "busy" in msg.lower():
                msg = f"Port {c.port} is in use by another application ({exc})"
            raise SerialTransportError(f"Cannot open {c.port}: {msg}") from exc

    def read(self) -> bytes:
        ser = self._ser
        if ser is None:
            raise SerialTransportError("Serial port not open")
        try:
            return ser.read(ser.in_waiting or 1)
        except (serial.SerialException, OSError, TypeError, AttributeError) as exc:
            raise SerialTransportError(f"Serial port {self.name} disconnected: {exc}") from exc

    def write(self, data: bytes) -> None:
        ser = self._ser
        if ser is None:
            raise SerialTransportError("Serial port not open")
        try:
            ser.write(data)
        except serial.SerialTimeoutException as exc:
            raise SerialTransportError(f"Serial write timeout on {self.name}") from exc
        except (serial.SerialException, OSError, TypeError, AttributeError) as exc:
            raise SerialTransportError(f"Serial port {self.name} disconnected: {exc}") from exc

    def close(self) -> None:
        ser, self._ser = self._ser, None
        if ser is not None:
            try:
                ser.close()
            except Exception:  # noqa: BLE001
                pass


class MockSerialTransport(SerialTransport):
    """In-memory serial device for tests.

    ``inject()`` simulates bytes arriving from the device, ``written`` collects
    bytes the bridge sends to the device, ``unplug()`` simulates a cable pull.
    """

    def __init__(self, name: str = "MOCK", fail_open: bool = False):
        self.name = name
        self.fail_open = fail_open
        self.is_open = False
        self._rx: queue.Queue[bytes] = queue.Queue()
        self._written = bytearray()
        self._cond = threading.Condition()
        self._unplugged = False

    def open(self) -> None:
        if self.fail_open:
            raise SerialTransportError(f"Cannot open {self.name}: access denied")
        self.is_open = True

    def read(self) -> bytes:
        if self._unplugged:
            raise SerialTransportError(f"Serial port {self.name} disconnected")
        try:
            return self._rx.get(timeout=0.02)
        except queue.Empty:
            return b""

    def write(self, data: bytes) -> None:
        if self._unplugged:
            raise SerialTransportError(f"Serial port {self.name} disconnected")
        with self._cond:
            self._written.extend(data)
            self._cond.notify_all()

    def close(self) -> None:
        self.is_open = False

    # --- test helpers ---
    def inject(self, data: bytes) -> None:
        self._rx.put(bytes(data))

    def unplug(self) -> None:
        self._unplugged = True

    @property
    def written(self) -> bytes:
        with self._cond:
            return bytes(self._written)

    def wait_for_written(self, n: int, timeout: float = 3.0) -> bytes:
        with self._cond:
            self._cond.wait_for(lambda: len(self._written) >= n, timeout)
            return bytes(self._written)
