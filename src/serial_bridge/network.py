# Copyright (C) 2026 mmaarof
# SPDX-License-Identifier: GPL-3.0-or-later

"""Network endpoints (TCP server, TCP client, UDP).

Each endpoint owns its own background threads. Callbacks are invoked from
those threads:
  on_data(bytes)                      data received from the network
  on_status(connected: bool, str)     connection state changes
  on_error(str)                       non-fatal problems worth showing
"""

from __future__ import annotations

import logging
import select
import socket
import sys
import threading
from typing import Callable

log = logging.getLogger(__name__)

DataCb = Callable[[bytes], None]
StatusCb = Callable[[bool, str], None]
ErrorCb = Callable[[str], None]

POLL = 0.1
RECV_SIZE = 65536
SEND_TIMEOUT = 5.0
MAX_UDP_PAYLOAD = 65507


class NetworkError(Exception):
    pass


def _noop(*_a):
    pass


def _family_for(ip: str) -> int:
    return socket.AF_INET6 if ":" in ip else socket.AF_INET


def _close(sock: socket.socket | None) -> None:
    if sock is None:
        return
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    try:
        sock.close()
    except OSError:
        pass


def _bind_reuse(sock: socket.socket) -> None:
    # On Windows SO_REUSEADDR allows port hijacking; use exclusive mode instead.
    if sys.platform == "win32":
        opt = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if opt is not None:
            sock.setsockopt(socket.SOL_SOCKET, opt, 1)
    else:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)


def _recv_ready(sock: socket.socket, timeout: float = POLL) -> bool:
    r, _, _ = select.select([sock], [], [], timeout)
    return bool(r)


class Endpoint:
    def __init__(self, on_data: DataCb = _noop, on_status: StatusCb = _noop,
                 on_error: ErrorCb = _noop):
        self.on_data = on_data
        self.on_status = on_status
        self.on_error = on_error
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    def _spawn(self, target, *args, name: str) -> threading.Thread:
        t = threading.Thread(target=target, args=args, name=name, daemon=True)
        self._threads.append(t)
        t.start()
        return t

    def start(self) -> None:
        raise NotImplementedError

    def send(self, data: bytes) -> int:
        """Send data; returns number of bytes actually sent (0 if no peer)."""
        raise NotImplementedError

    def _close_sockets(self) -> None:
        pass

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        self._close_sockets()
        for t in list(self._threads):
            if t is not threading.current_thread():
                t.join(timeout)
        self._threads.clear()

    @property
    def local_address(self):
        return None


class TcpServerEndpoint(Endpoint):
    def __init__(self, bind_ip: str, port: int, multi_client: bool = False,
                 max_clients: int = 8, **cbs):
        super().__init__(**cbs)
        self.bind_ip, self.port = bind_ip, port
        self.multi_client, self.max_clients = multi_client, max(1, max_clients)
        self._srv: socket.socket | None = None
        self._clients: dict[socket.socket, str] = {}
        self._lock = threading.Lock()

    @property
    def local_address(self):
        return self._srv.getsockname() if self._srv else None

    @property
    def client_count(self) -> int:
        with self._lock:
            return len(self._clients)

    def start(self) -> None:
        try:
            srv = socket.socket(_family_for(self.bind_ip), socket.SOCK_STREAM)
            _bind_reuse(srv)
            srv.bind((self.bind_ip, self.port))
            srv.listen(8)
            srv.settimeout(POLL)
        except OSError as exc:
            raise NetworkError(
                f"Cannot listen on {self.bind_ip}:{self.port}: {exc.strerror or exc}") from exc
        self._srv = srv
        self.on_status(False, f"Listening on {self.bind_ip}:{self.port}")
        self._spawn(self._accept_loop, name="tcp-accept")

    def _status_text(self) -> str:
        n = len(self._clients)
        if n == 0:
            return f"Listening on {self.bind_ip}:{self.port} (no client)"
        if n == 1:
            return f"Client connected: {next(iter(self._clients.values()))}"
        return f"{n} clients connected"

    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            try:
                conn, addr = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                if not self._stop.is_set():
                    self.on_error("TCP server socket closed unexpectedly")
                return
            peer = f"{addr[0]}:{addr[1]}"
            conn.settimeout(SEND_TIMEOUT)
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            old = []
            with self._lock:
                if not self.multi_client:
                    old = list(self._clients)  # newest client replaces old one
                    self._clients.clear()
                elif len(self._clients) >= self.max_clients:
                    _close(conn)
                    self.on_error(f"Rejected {peer}: max clients ({self.max_clients}) reached")
                    continue
                self._clients[conn] = peer
                text = self._status_text()
            for s in old:
                _close(s)
            self.on_status(True, text)
            self._spawn(self._client_loop, conn, peer, name=f"tcp-client-{peer}")

    def _drop(self, conn: socket.socket) -> None:
        with self._lock:
            removed = self._clients.pop(conn, None) is not None
            n = len(self._clients)
            text = self._status_text()
        _close(conn)
        if removed and not self._stop.is_set():
            self.on_status(n > 0, text)

    def _client_loop(self, conn: socket.socket, peer: str) -> None:
        try:
            while not self._stop.is_set():
                with self._lock:
                    if conn not in self._clients:
                        return
                if not _recv_ready(conn):
                    continue
                data = conn.recv(RECV_SIZE)
                if not data:
                    break
                self.on_data(data)
        except (OSError, ValueError):
            pass
        finally:
            self._drop(conn)

    def send(self, data: bytes) -> int:
        with self._lock:
            targets = list(self._clients)
        sent = 0
        for conn in targets:
            try:
                conn.sendall(data)
                sent = len(data)
            except OSError:
                self._drop(conn)
        return sent

    def _close_sockets(self) -> None:
        _close(self._srv)
        with self._lock:
            clients = list(self._clients)
            self._clients.clear()
        for c in clients:
            _close(c)


class TcpClientEndpoint(Endpoint):
    CONNECT_TIMEOUT = 3.0

    def __init__(self, host: str, port: int, auto_reconnect: bool = True,
                 retry_interval: float = 3.0, **cbs):
        super().__init__(**cbs)
        self.host, self.port = host, port
        self.auto_reconnect, self.retry_interval = auto_reconnect, retry_interval
        self._sock: socket.socket | None = None
        self._lock = threading.Lock()
        self.connected = threading.Event()

    def start(self) -> None:
        self._spawn(self._run, name="tcp-client")

    def _run(self) -> None:
        target = f"{self.host}:{self.port}"
        while not self._stop.is_set():
            self.on_status(False, f"Connecting to {target}...")
            try:
                sock = socket.create_connection((self.host, self.port), self.CONNECT_TIMEOUT)
                sock.settimeout(SEND_TIMEOUT)
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError as exc:
                if self._stop.is_set():
                    return
                reason = getattr(exc, "strerror", None) or str(exc) or type(exc).__name__
                if not self.auto_reconnect:
                    self.on_status(False, "Disconnected")
                    self.on_error(f"Cannot connect to {target}: {reason}")
                    return
                self.on_status(False, f"Connect to {target} failed ({reason}); "
                                      f"retrying in {self.retry_interval:g}s")
                self._stop.wait(self.retry_interval)
                continue
            with self._lock:
                self._sock = sock
            self.connected.set()
            self.on_status(True, f"Connected to {target}")
            try:
                while not self._stop.is_set():
                    if not _recv_ready(sock):
                        continue
                    data = sock.recv(RECV_SIZE)
                    if not data:
                        break
                    self.on_data(data)
            except (OSError, ValueError):
                pass
            with self._lock:
                self._sock = None
            self.connected.clear()
            _close(sock)
            if self._stop.is_set():
                return
            if not self.auto_reconnect:
                self.on_status(False, "Disconnected")
                self.on_error(f"Connection to {target} closed by remote host")
                return
            self.on_status(False, f"Connection lost; reconnecting in {self.retry_interval:g}s")
            self._stop.wait(self.retry_interval)

    def send(self, data: bytes) -> int:
        with self._lock:
            sock = self._sock
        if sock is None:
            return 0
        try:
            sock.sendall(data)
            return len(data)
        except OSError:
            # Wake the reader so it notices the broken connection.
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            return 0

    def _close_sockets(self) -> None:
        with self._lock:
            sock, self._sock = self._sock, None
        _close(sock)


class UdpEndpoint(Endpoint):
    def __init__(self, bind_ip: str, bind_port: int, remote_host: str = "",
                 remote_port: int = 0, reply_to_last_sender: bool = False, **cbs):
        super().__init__(**cbs)
        self.bind_ip, self.bind_port = bind_ip, bind_port
        self.remote_host, self.remote_port = (remote_host or "").strip(), remote_port
        self.reply_to_last_sender = reply_to_last_sender
        self.last_sender = None
        self._sock: socket.socket | None = None
        self._remote = None

    @property
    def local_address(self):
        return self._sock.getsockname() if self._sock else None

    def start(self) -> None:
        fam = _family_for(self.bind_ip)
        if self.remote_host:
            try:
                infos = socket.getaddrinfo(self.remote_host, self.remote_port, fam,
                                           socket.SOCK_DGRAM)
                self._remote = infos[0][4]
            except OSError as exc:
                raise NetworkError(f"Cannot resolve {self.remote_host}: {exc}") from exc
        try:
            sock = socket.socket(fam, socket.SOCK_DGRAM)
            _bind_reuse(sock)
            sock.bind((self.bind_ip, self.bind_port))
            sock.settimeout(POLL)
        except OSError as exc:
            raise NetworkError(f"Cannot bind UDP {self.bind_ip}:{self.bind_port}: "
                               f"{exc.strerror or exc}") from exc
        if sys.platform == "win32":
            # Stop ICMP port-unreachable from raising WSAECONNRESET on recv.
            try:
                sock.ioctl(socket.SIO_UDP_CONNRESET, False)  # type: ignore[attr-defined]
            except (AttributeError, OSError, ValueError):
                pass
        self._sock = sock
        port = sock.getsockname()[1]
        dest = f"{self.remote_host}:{self.remote_port}" if self._remote else "last sender"
        self.on_status(True, f"UDP {self.bind_ip}:{port} -> {dest}")
        self._spawn(self._run, name="udp")

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                data, addr = self._sock.recvfrom(RECV_SIZE)
            except socket.timeout:
                continue
            except ConnectionResetError:
                continue
            except OSError:
                if not self._stop.is_set():
                    self.on_error("UDP socket closed unexpectedly")
                return
            self.last_sender = addr
            if data:
                self.on_data(data)

    def send(self, data: bytes) -> int:
        sock = self._sock
        if sock is None:
            return 0
        if self.reply_to_last_sender and self.last_sender is not None:
            target = self.last_sender
        else:
            target = self._remote
        if target is None:
            return 0
        sent = 0
        try:
            for i in range(0, len(data), MAX_UDP_PAYLOAD):
                sent += sock.sendto(data[i:i + MAX_UDP_PAYLOAD], target)
        except OSError as exc:
            self.on_error(f"UDP send to {target[0]}:{target[1]} failed: {exc}")
        return sent

    def _close_sockets(self) -> None:
        sock, self._sock = self._sock, None
        _close(sock)
