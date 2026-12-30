"""Headless GUI smoke tests (QT_QPA_PLATFORM=offscreen)."""

import socket

import pytest
from conftest import free_port, recv_exact, wait_until

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from serial_bridge.config import MODE_TCP_SERVER, MODE_UDP, ConfigManager  # noqa: E402
from serial_bridge.gui import MainWindow, TrafficBuffer, render_chunk  # noqa: E402
from serial_bridge.serial_transport import MockSerialTransport  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def errors(monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: shown.append(a[1:]))
    return shown


def pump(qapp, pred, timeout=5):
    return wait_until(lambda: (qapp.processEvents(), pred())[1], timeout)


def test_window_roundtrip_config(qapp, tmp_path, errors):
    mgr = ConfigManager(tmp_path / "config.json")
    w = MainWindow(mgr)
    w.mode_combo.setCurrentText(MODE_UDP)
    assert w.mode_stack.currentIndex() == 2
    w.baud_combo.setCurrentText("250000")
    w.udp_reply.setChecked(True)
    w.save_config()
    w.close()
    w2 = MainWindow(mgr)
    c = w2.collect_config()
    assert c.network.mode == MODE_UDP and c.serial.baudrate == 250000
    assert c.network.udp_reply_to_last_sender
    w2.close()


def test_start_rejects_invalid(qapp, tmp_path, errors):
    w = MainWindow(ConfigManager(tmp_path / "c.json"))
    w.port_combo.clear()
    assert not w.start_bridge()
    assert errors and "Invalid settings" in errors[0][0]
    w.close()


def test_gui_bridge_end_to_end(qapp, tmp_path, errors):
    mock = MockSerialTransport()
    w = MainWindow(ConfigManager(tmp_path / "c.json"), serial_factory=lambda c: mock)
    w.port_combo.addItem("MOCK", "MOCK")
    w.port_combo.setCurrentIndex(w.port_combo.count() - 1)
    w.mode_combo.setCurrentText(MODE_TCP_SERVER)
    w.srv_ip.setText("127.0.0.1")
    port = free_port()
    w.srv_port.setValue(port)
    w.monitor_enable.setChecked(True)
    assert w.start_bridge(), errors
    assert not w.start_btn.isEnabled() and w.stop_btn.isEnabled()
    with socket.create_connection(("127.0.0.1", port)) as cli:
        assert pump(qapp, lambda: w.net_led.styleSheet().count("2ecc71"))
        cli.sendall(b"ping")
        assert mock.wait_for_written(4) == b"ping"
        mock.inject(b"pong")
        assert recv_exact(cli, 4) == b"pong"
        assert pump(qapp, lambda: "pong" in w.monitor.toPlainText())
        assert pump(qapp, lambda: w.counter_labels["serial_rx"].text() == "4 B")
        w.reset_counters()
        assert w.counter_labels["serial_rx"].text() == "0 B"
        mock.unplug()
        assert pump(qapp, lambda: w.start_btn.isEnabled())
        assert any("Bridge stopped" in e[0] for e in errors)
    w.stop_bridge()
    w.close()


def test_render_and_buffer():
    assert render_chunk("S>N", b"A\r\n\x00", False) == "[SER -> NET] A\\r\\n\\x00"
    assert render_chunk("N>S", b"\x01\xff", True) == "[NET -> SER] 01 FF"
    buf = TrafficBuffer(cap=100)
    buf.push("S>N", b"a" * 60)
    buf.push("S>N", b"b" * 60)  # exceeds cap -> skipped
    chunks, skipped = buf.drain(1000)
    assert chunks == [("S>N", b"a" * 60)] and skipped == 60
    buf.push("S>N", b"c" * 50)
    chunks, _ = buf.drain(20)
    assert chunks == [("S>N", b"c" * 20)]


def test_window_title_icon_and_counters(qapp, tmp_path):
    from PySide6.QtWidgets import QLabel

    import serial_bridge
    from serial_bridge.icon import build_app_icon, write_ico

    assert serial_bridge.__author__ == "mmaarof"
    assert "GPL-3.0" in serial_bridge.__license__

    w = MainWindow(ConfigManager(tmp_path / "c.json"))
    assert w.windowTitle() == "Serial-to-Ethernet Bridge v1.0.0"
    assert w.windowTitle().count("Serial-to-Ethernet Bridge") == 1
    assert not w.windowIcon().isNull()
    assert not build_app_icon().isNull()

    labels = {lbl.text() for lbl in w.findChildren(QLabel)}
    for expected in ("Serial TX:", "Serial RX:", "Ethernet TX:", "Ethernet RX:", "Dropped:"):
        assert expected in labels

    ico_path = tmp_path / "icon.ico"
    write_ico(ico_path)
    raw = ico_path.read_bytes()
    assert raw[:4] == b"\x00\x00\x01\x00" and len(raw) > 1000
    w.close()
