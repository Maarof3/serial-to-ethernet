import socket
import threading

import pytest
from conftest import free_port, wait_until

from serial_bridge.config import MODE_TCP_SERVER, MODE_UDP, AppConfig, ConfigError
from serial_bridge.engine import BridgeEngine, BridgeError
from serial_bridge.serial_transport import (MockSerialTransport, PySerialTransport,
                                            SerialTransportError)


def server_cfg(port):
    c = AppConfig()
    c.network.mode = MODE_TCP_SERVER
    c.network.server_bind_ip = "127.0.0.1"
    c.network.server_port = port
    return c


def test_serial_open_failure(make_bridge):
    mock = MockSerialTransport(fail_open=True)
    eng, _, rec = make_bridge(server_cfg(free_port()), mock=mock, start=False)
    with pytest.raises(BridgeError, match="access denied"):
        eng.start()
    assert not eng.running


def test_real_serial_nonexistent_port():
    c = server_cfg(free_port())
    c.serial.port = "COM_DOES_NOT_EXIST_99"
    t = PySerialTransport(c.serial)
    with pytest.raises(SerialTransportError, match="Cannot open"):
        t.open()
    eng = BridgeEngine(c)
    with pytest.raises(BridgeError):
        eng.start()
    assert not eng.running


def test_invalid_config_rejected():
    c = server_cfg(free_port())
    c.serial.port = "MOCK"
    c.network.server_bind_ip = "300.1.1.1"
    eng = BridgeEngine(c, serial_factory=lambda _: MockSerialTransport())
    with pytest.raises(ConfigError):
        eng.start()


def test_port_in_use_closes_serial(make_bridge):
    blocker = socket.socket()
    blocker.bind(("127.0.0.1", 0))
    blocker.listen(1)
    try:
        mock = MockSerialTransport()
        eng, _, rec = make_bridge(server_cfg(blocker.getsockname()[1]), mock=mock, start=False)
        with pytest.raises(BridgeError, match="Cannot listen"):
            eng.start()
        assert not mock.is_open and not eng.running
    finally:
        blocker.close()


def test_udp_bind_conflict(make_bridge):
    blocker = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    blocker.bind(("127.0.0.1", 0))
    try:
        c = AppConfig()
        c.network.mode = MODE_UDP
        c.network.udp_bind_ip = "127.0.0.1"
        c.network.udp_bind_port = blocker.getsockname()[1]
        eng, mock, _ = make_bridge(c, start=False)
        # Linux allows SO_REUSEADDR rebinding of UDP only if both set it; blocker did not.
        with pytest.raises(BridgeError):
            eng.start()
        assert not mock.is_open
    finally:
        blocker.close()


def test_serial_unplug_mid_stream_stops_cleanly(make_bridge):
    port = free_port()
    eng, mock, rec = make_bridge(server_cfg(port))
    with socket.create_connection(("127.0.0.1", port)) as cli:
        assert wait_until(rec.net_connected)
        mock.inject(b"data")
        cli.settimeout(3)
        assert cli.recv(4) == b"data"
        mock.unplug()
        assert rec.stopped_evt.wait(5)
        assert "disconnected" in rec.stopped[0]
        assert not eng.running and not mock.is_open
        assert rec.errors and rec.serial_status[-1][0] is False
        assert cli.recv(10) == b""  # network side was closed too


def test_serial_write_failure_stops(make_bridge):
    port = free_port()
    eng, mock, rec = make_bridge(server_cfg(port))
    with socket.create_connection(("127.0.0.1", port)) as cli:
        assert wait_until(rec.net_connected)
        mock._unplugged = True  # only affects write path once data arrives
        cli.sendall(b"boom")
        assert rec.stopped_evt.wait(5)
        assert not eng.running


def test_client_disconnect_mid_stream_keeps_bridge(make_bridge):
    port = free_port()
    eng, mock, rec = make_bridge(server_cfg(port))
    cli = socket.create_connection(("127.0.0.1", port))
    assert wait_until(rec.net_connected)
    import struct
    import sys
    fmt = "HH" if sys.platform == "win32" else "ii"
    cli.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack(fmt, 1, 0))
    cli.close()  # RST
    for _ in range(50):
        mock.inject(b"x" * 100)
    assert wait_until(lambda: not rec.net_connected())
    assert eng.running and not rec.stopped
    with socket.create_connection(("127.0.0.1", port)):
        assert wait_until(rec.net_connected)


def test_start_stop_repeatedly_no_thread_leak(make_bridge):
    port = free_port()
    base = threading.active_count()
    eng, mock, rec = make_bridge(server_cfg(port), start=False)
    for _ in range(5):
        eng.start()
        assert eng.running
        eng.stop()
        assert not eng.running
    assert wait_until(lambda: threading.active_count() <= base)


def test_double_start_and_double_stop(make_bridge):
    eng, mock, rec = make_bridge(server_cfg(free_port()))
    with pytest.raises(BridgeError):
        eng.start()
    eng.stop()
    eng.stop()


def test_stop_is_fast(make_bridge):
    import time
    eng, mock, rec = make_bridge(server_cfg(free_port()))
    t0 = time.monotonic()
    eng.stop()
    assert time.monotonic() - t0 < 1.5


def test_bounded_queue_drops_oldest():
    c = server_cfg(free_port())
    c.serial.port = "MOCK"
    eng = BridgeEngine(c, serial_factory=lambda _: MockSerialTransport(), queue_size=4)
    import queue
    q = queue.Queue(4)
    for i in range(10):
        eng._enqueue(q, bytes([i]) * 10)
    assert q.qsize() == 4
    assert [q.get()[0] for _ in range(4)] == [6, 7, 8, 9]
    assert eng.stats().dropped == 60
    eng.reset_stats()
    assert eng.stats().dropped == 0
