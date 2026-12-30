import os
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from serial_bridge.config import AppConfig  # noqa: E402
from serial_bridge.engine import BridgeCallbacks, BridgeEngine  # noqa: E402
from serial_bridge.serial_transport import MockSerialTransport  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def free_port(kind=socket.SOCK_STREAM) -> int:
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_until(pred, timeout=5.0, interval=0.01):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(interval)
    return pred()


def recv_exact(sock: socket.socket, n: int, timeout=5.0) -> bytes:
    sock.settimeout(timeout)
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            break
        buf += chunk
    return buf


class Recorder:
    """Collects engine callbacks for assertions."""

    def __init__(self):
        self.serial_status, self.net_status = [], []
        self.errors, self.stopped = [], []
        self.stopped_evt = threading.Event()

    def callbacks(self) -> BridgeCallbacks:
        def stopped(reason):
            self.stopped.append(reason)
            self.stopped_evt.set()
        return BridgeCallbacks(
            on_serial_status=lambda c, m: self.serial_status.append((c, m)),
            on_net_status=lambda c, m: self.net_status.append((c, m)),
            on_error=self.errors.append,
            on_stopped=stopped,
        )

    def net_connected(self) -> bool:
        return bool(self.net_status) and self.net_status[-1][0]


@pytest.fixture
def make_bridge():
    """Factory returning (engine, mock_serial, recorder); always stopped on teardown."""
    engines = []

    def factory(config: AppConfig, mock: MockSerialTransport | None = None, start=True):
        config.serial.port = config.serial.port or "MOCK"
        mock = mock or MockSerialTransport()
        rec = Recorder()
        eng = BridgeEngine(config, serial_factory=lambda c: mock, callbacks=rec.callbacks())
        engines.append(eng)
        if start:
            eng.start()
        return eng, mock, rec

    yield factory
    for e in engines:
        e.stop()


@pytest.fixture(autouse=True)
def no_leaked_threads():
    """Every test must leave zero extra non-daemon *and* bridge threads behind."""
    before = set(threading.enumerate())
    yield
    def leaked():
        return [t for t in threading.enumerate()
                if t not in before and t.is_alive() and t.name != "bridge-fail-stop"]
    wait_until(lambda: not leaked(), timeout=5)
    assert not leaked(), f"Leaked threads: {[t.name for t in leaked()]}"
