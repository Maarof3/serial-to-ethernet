# Copyright (C) 2026 mmaarof
# SPDX-License-Identifier: GPL-3.0-or-later

"""PySide6 main window."""

from __future__ import annotations

import threading
from collections import deque

from PySide6.QtCore import QByteArray, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QFont, QIntValidator
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout,
                               QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
                               QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from . import APP_DISPLAY_NAME, __author__, __version__
from .config import (BAUD_PRESETS, DATA_BITS, FLOW_CONTROLS, MAX_BAUD, MIN_BAUD, MODES,
                     PARITIES, STOP_BITS, AppConfig, ConfigError, ConfigManager)
from .engine import BridgeCallbacks, BridgeEngine, BridgeError
from .icon import build_app_icon
from .serial_transport import list_serial_ports

MONITOR_MAX_LINES = 2000
MONITOR_MAX_BYTES_PER_TICK = 4096
MONITOR_PENDING_CAP = 256 * 1024
UI_TICK_MS = 100


def fmt_bytes(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


def render_chunk(direction: str, data: bytes, hex_view: bool) -> str:
    arrow = "SER -> NET" if direction == "S>N" else "NET -> SER"
    if hex_view:
        body = data.hex(" ").upper()
    else:
        body = "".join(chr(b) if 32 <= b < 127 else
                       {10: "\\n", 13: "\\r", 9: "\\t"}.get(b, f"\\x{b:02x}") for b in data)
    return f"[{arrow}] {body}"


class _Signals(QObject):
    serial_status = Signal(bool, str)
    net_status = Signal(bool, str)
    error = Signal(str)
    stopped = Signal(str)


class TrafficBuffer:
    """Thread-safe bounded buffer between worker threads and the monitor."""

    def __init__(self, cap: int = MONITOR_PENDING_CAP):
        self._lock = threading.Lock()
        self._chunks: deque[tuple[str, bytes]] = deque()
        self._size = 0
        self.skipped = 0
        self.cap = cap

    def push(self, direction: str, data: bytes) -> None:
        with self._lock:
            if self._size + len(data) > self.cap:
                self.skipped += len(data)
                return
            self._chunks.append((direction, data))
            self._size += len(data)

    def drain(self, max_bytes: int) -> tuple[list[tuple[str, bytes]], int]:
        out, taken = [], 0
        with self._lock:
            while self._chunks and taken < max_bytes:
                d, b = self._chunks.popleft()
                if taken + len(b) > max_bytes:
                    keep = max_bytes - taken
                    self._chunks.appendleft((d, b[keep:]))
                    b = b[:keep]
                self._size -= len(b)
                taken += len(b)
                out.append((d, b))
            # Anything left beyond one tick's budget is skipped to stay responsive.
            if self._size > max_bytes * 4:
                self.skipped += self._size
                self._chunks.clear()
                self._size = 0
            skipped, self.skipped = self.skipped, 0
        return out, skipped

    def clear(self) -> None:
        with self._lock:
            self._chunks.clear()
            self._size = 0
            self.skipped = 0


class MainWindow(QMainWindow):
    def __init__(self, config_manager: ConfigManager | None = None, serial_factory=None):
        super().__init__()
        self.cfg_mgr = config_manager or ConfigManager()
        self.config = self.cfg_mgr.load()
        self.serial_factory = serial_factory
        self.engine: BridgeEngine | None = None
        self.traffic = TrafficBuffer()
        self.monitor_paused = False

        self.sig = _Signals()
        self.sig.serial_status.connect(self._on_serial_status)
        self.sig.net_status.connect(self._on_net_status)
        self.sig.error.connect(self._on_error)
        self.sig.stopped.connect(self._on_stopped)

        self.setWindowTitle(f"{APP_DISPLAY_NAME} v{__version__}")
        self.setWindowIcon(build_app_icon())
        self._build_ui()
        self.refresh_ports()
        self._apply_config(self.config)
        self._set_running(False)

        self.timer = QTimer(self)
        self.timer.setInterval(UI_TICK_MS)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _build_ui(self) -> None:
        help_menu = self.menuBar().addMenu("&Help")
        about_act = help_menu.addAction("&About")
        about_act.triggered.connect(self.show_about)

        central = QWidget()
        root = QVBoxLayout(central)
        top = QHBoxLayout()
        top.addWidget(self._build_serial_group(), 1)
        top.addWidget(self._build_net_group(), 1)
        root.addLayout(top)
        root.addWidget(self._build_controls())
        root.addWidget(self._build_monitor(), 1)
        self.setCentralWidget(central)
        self.status_msg = QLabel("Ready")
        self.statusBar().addWidget(self.status_msg, 1)
        self.statusBar().addPermanentWidget(QLabel(f"Author: {__author__} | GPL-3.0"))
        self.resize(900, 680)

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            f"About {APP_DISPLAY_NAME}",
            f"<b>{APP_DISPLAY_NAME} v{__version__}</b><br><br>"
            "Bidirectional Serial (COM) to TCP/UDP Ethernet bridge.<br><br>"
            f"Author: <b>{__author__}</b><br>"
            "License: GNU General Public License v3.0 (GPL-3.0)",
        )

    def _build_serial_group(self) -> QGroupBox:
        g = QGroupBox("Serial Settings")
        f = QFormLayout(g)
        row = QHBoxLayout()
        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(220)
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self.refresh_ports)
        row.addWidget(self.port_combo, 1)
        row.addWidget(self.refresh_btn)
        f.addRow("Port:", row)

        self.baud_combo = QComboBox()
        self.baud_combo.setEditable(True)
        self.baud_combo.addItems([str(b) for b in BAUD_PRESETS])
        self.baud_combo.lineEdit().setValidator(QIntValidator(MIN_BAUD, MAX_BAUD, self))
        f.addRow("Baudrate:", self.baud_combo)

        self.databits_combo = QComboBox()
        self.databits_combo.addItems([str(b) for b in DATA_BITS])
        f.addRow("Data bits:", self.databits_combo)
        self.parity_combo = QComboBox()
        self.parity_combo.addItems(PARITIES)
        f.addRow("Parity:", self.parity_combo)
        self.stopbits_combo = QComboBox()
        self.stopbits_combo.addItems([f"{s:g}" for s in STOP_BITS])
        f.addRow("Stop bits:", self.stopbits_combo)
        self.flow_combo = QComboBox()
        self.flow_combo.addItems(FLOW_CONTROLS)
        f.addRow("Flow control:", self.flow_combo)
        self.serial_group = g
        return g

    def _build_net_group(self) -> QGroupBox:
        g = QGroupBox("Ethernet Settings")
        v = QVBoxLayout(g)
        f = QFormLayout()
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(MODES)
        f.addRow("Protocol:", self.mode_combo)
        v.addLayout(f)

        self.mode_stack = QStackedWidget()
        # TCP server
        w = QWidget()
        fs = QFormLayout(w)
        fs.setContentsMargins(0, 0, 0, 0)
        self.srv_ip = QLineEdit()
        self.srv_port = self._port_spin()
        self.srv_multi = QCheckBox("Allow multiple clients (broadcast)")
        self.srv_max = QSpinBox()
        self.srv_max.setRange(1, 64)
        self.srv_multi.toggled.connect(self.srv_max.setEnabled)
        fs.addRow("Bind IP:", self.srv_ip)
        fs.addRow("Listen port:", self.srv_port)
        fs.addRow(self.srv_multi)
        fs.addRow("Max clients:", self.srv_max)
        self.mode_stack.addWidget(w)
        # TCP client
        w = QWidget()
        fc = QFormLayout(w)
        fc.setContentsMargins(0, 0, 0, 0)
        self.cli_host = QLineEdit()
        self.cli_port = self._port_spin()
        self.cli_reconnect = QCheckBox("Auto-reconnect")
        self.cli_retry = QDoubleSpinBox()
        self.cli_retry.setRange(0.1, 3600)
        self.cli_retry.setDecimals(1)
        self.cli_retry.setSuffix(" s")
        self.cli_reconnect.toggled.connect(self.cli_retry.setEnabled)
        fc.addRow("Remote host:", self.cli_host)
        fc.addRow("Remote port:", self.cli_port)
        fc.addRow(self.cli_reconnect)
        fc.addRow("Retry interval:", self.cli_retry)
        self.mode_stack.addWidget(w)
        # UDP
        w = QWidget()
        fu = QFormLayout(w)
        fu.setContentsMargins(0, 0, 0, 0)
        self.udp_ip = QLineEdit()
        self.udp_port = self._port_spin(minimum=0)
        self.udp_rhost = QLineEdit()
        self.udp_rport = self._port_spin()
        self.udp_reply = QCheckBox("Reply to last sender")
        fu.addRow("Local bind IP:", self.udp_ip)
        fu.addRow("Local port:", self.udp_port)
        fu.addRow("Remote IP/host:", self.udp_rhost)
        fu.addRow("Remote port:", self.udp_rport)
        fu.addRow(self.udp_reply)
        self.mode_stack.addWidget(w)

        self.mode_combo.currentIndexChanged.connect(self.mode_stack.setCurrentIndex)
        v.addWidget(self.mode_stack)
        v.addStretch(1)
        self.net_group = g
        return g

    @staticmethod
    def _port_spin(minimum: int = 1) -> QSpinBox:
        s = QSpinBox()
        s.setRange(minimum, 65535)
        return s

    def _build_controls(self) -> QGroupBox:
        g = QGroupBox("Bridge Controls")
        grid = QGridLayout(g)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        self.start_btn = QPushButton("Start")
        self.stop_btn = QPushButton("Stop")
        self.start_btn.setMinimumHeight(30)
        self.stop_btn.setMinimumHeight(30)
        self.start_btn.clicked.connect(self.start_bridge)
        self.stop_btn.clicked.connect(self.stop_bridge)
        grid.addWidget(self.start_btn, 0, 0)
        grid.addWidget(self.stop_btn, 1, 0)

        self.serial_led = QLabel()
        self.net_led = QLabel()
        self.serial_state = QLabel("Closed")
        self.net_state = QLabel("Stopped")
        grid.addWidget(QLabel("Serial:"), 0, 1)
        grid.addWidget(self.serial_led, 0, 2)
        grid.addWidget(self.serial_state, 0, 3)
        grid.addWidget(QLabel("Ethernet:"), 1, 1)
        grid.addWidget(self.net_led, 1, 2)
        grid.addWidget(self.net_state, 1, 3)
        grid.setColumnStretch(3, 1)

        self.counter_labels = {}
        layout_spec = (
            ("serial_tx", "Serial TX", 0, 4),
            ("serial_rx", "Serial RX", 0, 6),
            ("net_tx", "Ethernet TX", 1, 4),
            ("net_rx", "Ethernet RX", 1, 6),
            ("dropped", "Dropped", 2, 4),
        )
        for key, text, row, col in layout_spec:
            lbl = QLabel("0 B")
            lbl.setMinimumWidth(80)
            self.counter_labels[key] = lbl
            grid.addWidget(QLabel(f"{text}:"), row, col, Qt.AlignmentFlag.AlignRight)
            grid.addWidget(lbl, row, col + 1, Qt.AlignmentFlag.AlignLeft)

        self.reset_btn = QPushButton("Reset counters")
        self.reset_btn.clicked.connect(self.reset_counters)
        grid.addWidget(self.reset_btn, 2, 6, 1, 2)
        self._set_led(self.serial_led, False)
        self._set_led(self.net_led, False)
        return g

    def _build_monitor(self) -> QGroupBox:
        g = QGroupBox("Traffic Monitor")
        v = QVBoxLayout(g)
        row = QHBoxLayout()
        self.monitor_enable = QCheckBox("Enabled")
        self.monitor_enable.toggled.connect(self._on_monitor_toggled)
        self.monitor_on = False
        self.hex_check = QCheckBox("Hex view")
        self.pause_btn = QPushButton("Pause")
        self.pause_btn.setCheckable(True)
        self.pause_btn.toggled.connect(self._on_pause)
        self.clear_btn = QPushButton("Clear")
        for w in (self.monitor_enable, self.hex_check):
            row.addWidget(w)
        row.addStretch(1)
        row.addWidget(self.pause_btn)
        row.addWidget(self.clear_btn)
        v.addLayout(row)
        self.monitor = QPlainTextEdit()
        self.monitor.setReadOnly(True)
        self.monitor.setMaximumBlockCount(MONITOR_MAX_LINES)  # ring buffer
        self.monitor.setUndoRedoEnabled(False)
        self.monitor.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        font = QFont("Consolas")
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.monitor.setFont(font)
        self.clear_btn.clicked.connect(self._clear_monitor)
        v.addWidget(self.monitor)
        return g

    def refresh_ports(self) -> None:
        current = self.port_combo.currentData() or self.config.serial.port
        self.port_combo.clear()
        ports = list_serial_ports()
        for p in ports:
            self.port_combo.addItem(p.label, p.device)
        self._select_port(current)
        self.status_msg.setText(f"Found {len(ports)} serial port(s)")

    def _select_port(self, device: str) -> None:
        if not device:
            return
        idx = self.port_combo.findData(device)
        if idx < 0:
            self.port_combo.addItem(f"{device} (not found)", device)
            idx = self.port_combo.count() - 1
        self.port_combo.setCurrentIndex(idx)

    def _apply_config(self, c: AppConfig) -> None:
        s, n = c.serial, c.network
        self._select_port(s.port)
        self.baud_combo.setCurrentText(str(s.baudrate))
        self.databits_combo.setCurrentText(str(s.bytesize))
        self.parity_combo.setCurrentText(s.parity)
        self.stopbits_combo.setCurrentText(f"{s.stopbits:g}")
        self.flow_combo.setCurrentText(s.flow_control)
        self.mode_combo.setCurrentIndex(MODES.index(n.mode) if n.mode in MODES else 0)
        self.mode_stack.setCurrentIndex(self.mode_combo.currentIndex())
        self.srv_ip.setText(n.server_bind_ip)
        self.srv_port.setValue(n.server_port)
        self.srv_multi.setChecked(n.server_multi_client)
        self.srv_max.setValue(n.server_max_clients)
        self.srv_max.setEnabled(n.server_multi_client)
        self.cli_host.setText(n.client_host)
        self.cli_port.setValue(n.client_port)
        self.cli_reconnect.setChecked(n.client_auto_reconnect)
        self.cli_retry.setValue(n.client_retry_interval)
        self.cli_retry.setEnabled(n.client_auto_reconnect)
        self.udp_ip.setText(n.udp_bind_ip)
        self.udp_port.setValue(n.udp_bind_port)
        self.udp_rhost.setText(n.udp_remote_host)
        self.udp_rport.setValue(n.udp_remote_port)
        self.udp_reply.setChecked(n.udp_reply_to_last_sender)
        self.hex_check.setChecked(c.ui.hex_view)
        self.monitor_enable.setChecked(c.ui.monitor_enabled)
        if c.ui.geometry:
            try:
                self.restoreGeometry(QByteArray.fromBase64(c.ui.geometry.encode()))
            except Exception:
                pass

    def collect_config(self) -> AppConfig:
        c = AppConfig()
        s, n = c.serial, c.network
        s.port = self.port_combo.currentData() or ""
        try:
            s.baudrate = int(self.baud_combo.currentText().strip())
        except ValueError:
            s.baudrate = -1
        s.bytesize = int(self.databits_combo.currentText())
        s.parity = self.parity_combo.currentText()
        s.stopbits = float(self.stopbits_combo.currentText())
        s.flow_control = self.flow_combo.currentText()
        n.mode = self.mode_combo.currentText()
        n.server_bind_ip = self.srv_ip.text().strip()
        n.server_port = self.srv_port.value()
        n.server_multi_client = self.srv_multi.isChecked()
        n.server_max_clients = self.srv_max.value()
        n.client_host = self.cli_host.text().strip()
        n.client_port = self.cli_port.value()
        n.client_auto_reconnect = self.cli_reconnect.isChecked()
        n.client_retry_interval = float(self.cli_retry.value())
        n.udp_bind_ip = self.udp_ip.text().strip()
        n.udp_bind_port = self.udp_port.value()
        n.udp_remote_host = self.udp_rhost.text().strip()
        n.udp_remote_port = self.udp_rport.value()
        n.udp_reply_to_last_sender = self.udp_reply.isChecked()
        c.ui.hex_view = self.hex_check.isChecked()
        c.ui.monitor_enabled = self.monitor_enable.isChecked()
        c.ui.geometry = bytes(self.saveGeometry().toBase64()).decode()
        return c

    def save_config(self) -> None:
        try:
            self.cfg_mgr.save(self.collect_config())
        except OSError as exc:
            self.status_msg.setText(f"Could not save settings: {exc}")

    def _callbacks(self) -> BridgeCallbacks:
        return BridgeCallbacks(
            on_serial_status=self.sig.serial_status.emit,
            on_net_status=self.sig.net_status.emit,
            on_traffic=self._on_traffic,
            on_error=self.sig.error.emit,
            on_stopped=self.sig.stopped.emit,
        )

    def start_bridge(self) -> bool:
        if self.engine and self.engine.running:
            return True
        cfg = self.collect_config()
        try:
            cfg.ensure_valid()
        except ConfigError as exc:
            self._show_error("Invalid settings", "\n".join(f"- {e}" for e in exc.errors))
            return False
        self.save_config()
        kwargs = {"serial_factory": self.serial_factory} if self.serial_factory else {}
        engine = BridgeEngine(cfg, callbacks=self._callbacks(), **kwargs)
        try:
            engine.start()
        except (BridgeError, ConfigError) as exc:
            self._show_error("Cannot start bridge", str(exc))
            return False
        self.engine = engine
        self._set_running(True)
        self.status_msg.setText("Bridge running")
        return True

    def stop_bridge(self) -> None:
        if self.engine:
            self.engine.stop()
        self._set_running(False)
        self.status_msg.setText("Bridge stopped")

    def reset_counters(self) -> None:
        if self.engine:
            self.engine.reset_stats()
        for lbl in self.counter_labels.values():
            lbl.setText("0 B")

    def _set_running(self, running: bool) -> None:
        self.start_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        self.serial_group.setEnabled(not running)
        self.net_group.setEnabled(not running)

    def _show_error(self, title: str, text: str) -> None:
        self.status_msg.setText(f"{title}: {text.splitlines()[0] if text else ''}")
        QMessageBox.critical(self, title, text)

    @staticmethod
    def _set_led(label: QLabel, on: bool, warn: bool = False) -> None:
        color = "#2ecc71" if on else ("#f39c12" if warn else "#7f8c8d")
        label.setFixedSize(14, 14)
        label.setStyleSheet(f"background:{color}; border-radius:7px;")

    def _on_serial_status(self, connected: bool, msg: str) -> None:
        self._set_led(self.serial_led, connected)
        self.serial_state.setText(msg)

    def _on_net_status(self, connected: bool, msg: str) -> None:
        running = bool(self.engine and self.engine.running)
        self._set_led(self.net_led, connected, warn=running and not connected)
        self.net_state.setText(msg)

    def _on_error(self, msg: str) -> None:
        self.status_msg.setText(f"Error: {msg}")
        self._append_monitor_line(f"[ERROR] {msg}")

    def _on_stopped(self, reason: str) -> None:
        self._set_running(False)
        self._show_error("Bridge stopped", reason)

    def _on_traffic(self, direction: str, data: bytes) -> None:
        if self.monitor_on and not self.monitor_paused:
            self.traffic.push(direction, data)

    def _on_monitor_toggled(self, on: bool) -> None:
        self.monitor_on = on
        if not on:
            self.traffic.clear()

    def _on_pause(self, paused: bool) -> None:
        self.monitor_paused = paused
        self.pause_btn.setText("Resume" if paused else "Pause")

    def _clear_monitor(self) -> None:
        self.traffic.clear()
        self.monitor.clear()

    def _append_monitor_line(self, line: str) -> None:
        self.monitor.appendPlainText(line)

    def _tick(self) -> None:
        if self.engine:
            st = self.engine.stats()
            for key, lbl in self.counter_labels.items():
                lbl.setText(fmt_bytes(getattr(st, key)))
        chunks, skipped = self.traffic.drain(MONITOR_MAX_BYTES_PER_TICK)
        if not chunks and not skipped:
            return
        hex_view = self.hex_check.isChecked()
        lines = [render_chunk(d, b, hex_view) for d, b in chunks]
        if skipped:
            lines.append(f"[... {skipped} bytes not displayed (rate limit) ...]")
        self.monitor.appendPlainText("\n".join(lines))
        sb = self.monitor.verticalScrollBar()
        sb.setValue(sb.maximum())

    def bring_to_front(self) -> None:
        self.setWindowState((self.windowState() & ~Qt.WindowState.WindowMinimized)
                            | Qt.WindowState.WindowActive)
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event: QCloseEvent) -> None:
        self.save_config()
        if self.engine:
            self.engine.stop()
        self.timer.stop()
        event.accept()
