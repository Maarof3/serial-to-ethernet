"""Bridge engine: wires a serial transport to a network endpoint.

Threads:
  serial-reader : serial.read() -> net queue
  net-writer    : net queue -> endpoint.send()
  serial-writer : serial queue -> serial.write()
  (endpoint threads push received network data into the serial queue)

Queues are bounded; when full the oldest chunk is dropped and counted so a
stalled peer can never cause unbounded memory growth.
"""

from __future__ import annotations

import logging
import queue
import threading
from dataclasses import dataclass
from typing import Callable

from .config import (MODE_TCP_CLIENT, MODE_TCP_SERVER, AppConfig, NetworkConfig)
from .network import (Endpoint, NetworkError, TcpClientEndpoint, TcpServerEndpoint,
                      UdpEndpoint)
from .serial_transport import PySerialTransport, SerialTransport, SerialTransportError

log = logging.getLogger(__name__)

QUEUE_MAX_CHUNKS = 1024


class BridgeError(Exception):
    pass


@dataclass
class Stats:
    serial_rx: int = 0   # bytes read from serial
    serial_tx: int = 0   # bytes written to serial
    net_rx: int = 0      # bytes received from network
    net_tx: int = 0      # bytes sent to network
    dropped: int = 0     # bytes dropped (no peer / queue overflow)


@dataclass
class BridgeCallbacks:
    """All callbacks are invoked from worker threads; GUI code must marshal
    them to the GUI thread (the Qt GUI uses queued signals)."""
    on_serial_status: Callable[[bool, str], None] = lambda c, m: None
    on_net_status: Callable[[bool, str], None] = lambda c, m: None
    on_traffic: Callable[[str, bytes], None] = lambda d, b: None  # "S>N" / "N>S"
    on_error: Callable[[str], None] = lambda m: None
    on_stopped: Callable[[str], None] = lambda reason: None       # after fatal stop


def make_endpoint(net: NetworkConfig, **cbs) -> Endpoint:
    if net.mode == MODE_TCP_SERVER:
        return TcpServerEndpoint(net.server_bind_ip, net.server_port,
                                 net.server_multi_client, net.server_max_clients, **cbs)
    if net.mode == MODE_TCP_CLIENT:
        return TcpClientEndpoint(net.client_host.strip(), net.client_port,
                                 net.client_auto_reconnect, net.client_retry_interval, **cbs)
    return UdpEndpoint(net.udp_bind_ip, net.udp_bind_port, net.udp_remote_host,
                       net.udp_remote_port, net.udp_reply_to_last_sender, **cbs)


class BridgeEngine:
    def __init__(self, config: AppConfig,
                 serial_factory: Callable[[AppConfig], SerialTransport] | None = None,
                 callbacks: BridgeCallbacks | None = None,
                 queue_size: int = QUEUE_MAX_CHUNKS):
        self.config = config
        self.serial_factory = serial_factory or (lambda c: PySerialTransport(c.serial))
        self.cb = callbacks or BridgeCallbacks()
        self.serial: SerialTransport | None = None
        self.endpoint: Endpoint | None = None
        self._net_q: queue.Queue[bytes] = queue.Queue(queue_size)
        self._ser_q: queue.Queue[bytes] = queue.Queue(queue_size)
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._stats = Stats()
        self._stats_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._running = False
        self._failing = False

    # ---------- public API ----------
    @property
    def running(self) -> bool:
        return self._running

    def stats(self) -> Stats:
        with self._stats_lock:
            return Stats(**vars(self._stats))

    def reset_stats(self) -> None:
        with self._stats_lock:
            self._stats = Stats()

    def start(self) -> None:
        with self._state_lock:
            if self._running:
                raise BridgeError("Bridge already running")
            self.config.ensure_valid()
            self._stop.clear()
            self._failing = False
            serial = self.serial_factory(self.config)
            try:
                serial.open()
            except SerialTransportError as exc:
                raise BridgeError(str(exc)) from exc
            except Exception as exc:  # noqa: BLE001
                raise BridgeError(f"Cannot open serial port: {exc}") from exc
            self.serial = serial
            self.cb.on_serial_status(True, f"Open: {self._serial_desc()}")
            self.endpoint = make_endpoint(self.config.network, on_data=self._on_net_data,
                                          on_status=self.cb.on_net_status,
                                          on_error=self.cb.on_error)
            try:
                self.endpoint.start()
            except NetworkError as exc:
                self.endpoint = None
                serial.close()
                self.serial = None
                self.cb.on_serial_status(False, "Closed")
                raise BridgeError(str(exc)) from exc
            for target, name in ((self._serial_reader, "serial-reader"),
                                 (self._serial_writer, "serial-writer"),
                                 (self._net_writer, "net-writer")):
                t = threading.Thread(target=target, name=name, daemon=True)
                self._threads.append(t)
                t.start()
            self._running = True

    def stop(self, timeout: float = 3.0) -> None:
        with self._state_lock:
            if not self._running and not self._threads:
                return
            self._stop.set()
            if self.endpoint:
                self.endpoint.stop(timeout)
            for t in self._threads:
                if t is not threading.current_thread():
                    t.join(timeout)
            self._threads.clear()
            if self.serial:
                self.serial.close()
            self.serial = None
            self.endpoint = None
            for q in (self._net_q, self._ser_q):
                while not q.empty():
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        break
            self._running = False
        self.cb.on_serial_status(False, "Closed")
        self.cb.on_net_status(False, "Stopped")

    # ---------- internals ----------
    def _serial_desc(self) -> str:
        s = self.config.serial
        par = s.parity[0]
        return f"{s.port} {s.baudrate} {s.bytesize}{par}{s.stopbits:g}"

    def _add(self, field: str, n: int) -> None:
        with self._stats_lock:
            setattr(self._stats, field, getattr(self._stats, field) + n)

    def _enqueue(self, q: queue.Queue, data: bytes) -> None:
        while True:
            try:
                q.put_nowait(data)
                return
            except queue.Full:
                try:
                    old = q.get_nowait()
                    self._add("dropped", len(old))
                except queue.Empty:
                    pass

    def _fail(self, message: str) -> None:
        """Fatal error from a worker: stop asynchronously and report."""
        with self._stats_lock:
            if self._failing or self._stop.is_set():
                return
            self._failing = True
        self.cb.on_error(message)

        def _do():
            self.stop()
            self.cb.on_stopped(message)
        threading.Thread(target=_do, name="bridge-fail-stop", daemon=True).start()

    def _on_net_data(self, data: bytes) -> None:
        self._add("net_rx", len(data))
        self.cb.on_traffic("N>S", data)
        self._enqueue(self._ser_q, data)

    def _serial_reader(self) -> None:
        while not self._stop.is_set():
            try:
                data = self.serial.read()
            except SerialTransportError as exc:
                self._fail(str(exc))
                return
            except Exception as exc:  # noqa: BLE001
                self._fail(f"Serial read error: {exc}")
                return
            if data:
                self._add("serial_rx", len(data))
                self.cb.on_traffic("S>N", data)
                self._enqueue(self._net_q, data)

    def _serial_writer(self) -> None:
        while not self._stop.is_set():
            try:
                data = self._ser_q.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                self.serial.write(data)
                self._add("serial_tx", len(data))
            except SerialTransportError as exc:
                self._fail(str(exc))
                return
            except Exception as exc:  # noqa: BLE001
                self._fail(f"Serial write error: {exc}")
                return

    def _net_writer(self) -> None:
        while not self._stop.is_set():
            try:
                data = self._net_q.get(timeout=0.1)
            except queue.Empty:
                continue
            ep = self.endpoint
            sent = ep.send(data) if ep else 0
            if sent:
                self._add("net_tx", sent)
            else:
                self._add("dropped", len(data))
