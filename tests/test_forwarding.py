import os
import socket
import time

from conftest import free_port, recv_exact, wait_until

from serial_bridge.config import MODE_TCP_CLIENT, MODE_TCP_SERVER, MODE_UDP, AppConfig


# ---------------------------------------------------------------- TCP server
def server_cfg(port, multi=False):
    c = AppConfig()
    c.network.mode = MODE_TCP_SERVER
    c.network.server_bind_ip = "127.0.0.1"
    c.network.server_port = port
    c.network.server_multi_client = multi
    return c


def test_tcp_server_bidirectional(make_bridge):
    port = free_port()
    eng, mock, rec = make_bridge(server_cfg(port))
    with socket.create_connection(("127.0.0.1", port)) as cli:
        assert wait_until(rec.net_connected)
        cli.sendall(b"hello serial")
        assert mock.wait_for_written(12) == b"hello serial"
        mock.inject(b"hello net")
        assert recv_exact(cli, 9) == b"hello net"
    st = eng.stats()
    assert st.net_rx == 12 and st.serial_tx == 12
    assert st.serial_rx == 9 and st.net_tx == 9


def test_tcp_server_binary_and_large_payload(make_bridge):
    port = free_port()
    eng, mock, rec = make_bridge(server_cfg(port))
    payload = os.urandom(256 * 1024)
    with socket.create_connection(("127.0.0.1", port)) as cli:
        assert wait_until(rec.net_connected)
        cli.sendall(payload)
        assert mock.wait_for_written(len(payload), timeout=10) == payload
        blob = bytes(range(256)) * 64
        for i in range(0, len(blob), 1000):
            mock.inject(blob[i:i + 1000])
        assert recv_exact(cli, len(blob)) == blob


def test_tcp_server_client_reconnect_replaces_old(make_bridge):
    port = free_port()
    eng, mock, rec = make_bridge(server_cfg(port))
    c1 = socket.create_connection(("127.0.0.1", port))
    assert wait_until(lambda: eng.endpoint.client_count == 1)
    c1.close()
    assert wait_until(lambda: eng.endpoint.client_count == 0)
    assert wait_until(lambda: not rec.net_status[-1][0])
    with socket.create_connection(("127.0.0.1", port)) as c2:
        assert wait_until(lambda: eng.endpoint.client_count == 1)
        # a newer client replaces the existing one in single-client mode
        with socket.create_connection(("127.0.0.1", port)) as c3:
            c2.settimeout(3)
            assert wait_until(lambda: eng.endpoint.client_count == 1)
            assert c2.recv(10) == b""  # old client was closed
            mock.inject(b"x")
            assert recv_exact(c3, 1) == b"x"


def test_tcp_server_multi_client_broadcast(make_bridge):
    port = free_port()
    eng, mock, rec = make_bridge(server_cfg(port, multi=True))
    clients = [socket.create_connection(("127.0.0.1", port)) for _ in range(3)]
    try:
        assert wait_until(lambda: eng.endpoint.client_count == 3)
        mock.inject(b"broadcast")
        for c in clients:
            assert recv_exact(c, 9) == b"broadcast"
        clients[1].sendall(b"from-1")
        assert mock.wait_for_written(6) == b"from-1"
    finally:
        for c in clients:
            c.close()


def test_tcp_server_max_clients(make_bridge):
    port = free_port()
    cfg = server_cfg(port, multi=True)
    cfg.network.server_max_clients = 1
    eng, mock, rec = make_bridge(cfg)
    with socket.create_connection(("127.0.0.1", port)):
        assert wait_until(lambda: eng.endpoint.client_count == 1)
        with socket.create_connection(("127.0.0.1", port)) as c2:
            c2.settimeout(3)
            assert c2.recv(10) == b""
        assert wait_until(lambda: any("max clients" in e for e in rec.errors))


def test_tcp_server_no_client_drops_counted(make_bridge):
    eng, mock, rec = make_bridge(server_cfg(free_port()))
    mock.inject(b"nobody")
    assert wait_until(lambda: eng.stats().dropped == 6)


# ---------------------------------------------------------------- TCP client
class Server:
    def __init__(self, port=0):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", port))
        self.sock.listen(1)
        self.sock.settimeout(5)
        self.port = self.sock.getsockname()[1]

    def accept(self):
        conn, _ = self.sock.accept()
        return conn

    def close(self):
        self.sock.close()


def client_cfg(port, reconnect=True, interval=0.2):
    c = AppConfig()
    c.network.mode = MODE_TCP_CLIENT
    c.network.client_host = "127.0.0.1"
    c.network.client_port = port
    c.network.client_auto_reconnect = reconnect
    c.network.client_retry_interval = interval
    return c


def test_tcp_client_bidirectional(make_bridge):
    srv = Server()
    try:
        eng, mock, rec = make_bridge(client_cfg(srv.port))
        conn = srv.accept()
        assert wait_until(rec.net_connected)
        conn.sendall(b"to-serial")
        assert mock.wait_for_written(9) == b"to-serial"
        mock.inject(b"to-net")
        assert recv_exact(conn, 6) == b"to-net"
        conn.close()
    finally:
        srv.close()


def test_tcp_client_server_drop_and_auto_reconnect(make_bridge):
    srv = Server()
    port = srv.port
    try:
        eng, mock, rec = make_bridge(client_cfg(port))
        conn = srv.accept()
        assert wait_until(rec.net_connected)
        conn.close()
        srv.close()  # server goes away completely
        assert wait_until(lambda: not rec.net_connected())
        time.sleep(0.5)  # a few failed retries happen here
        assert eng.running
        srv = Server(port)  # server comes back
        conn = srv.accept()
        assert wait_until(rec.net_connected)
        mock.inject(b"after-reconnect")
        assert recv_exact(conn, 15) == b"after-reconnect"
        conn.sendall(b"back")
        assert mock.wait_for_written(4) == b"back"
        conn.close()
    finally:
        srv.close()


def test_tcp_client_starts_before_server(make_bridge):
    port = free_port()
    eng, mock, rec = make_bridge(client_cfg(port))
    time.sleep(0.4)
    assert not rec.net_connected() and eng.running
    srv = Server(port)
    try:
        conn = srv.accept()
        assert wait_until(rec.net_connected)
        conn.close()
    finally:
        srv.close()


def test_tcp_client_no_reconnect_reports_error(make_bridge):
    port = free_port()
    eng, mock, rec = make_bridge(client_cfg(port, reconnect=False))
    assert wait_until(lambda: any("Cannot connect" in e for e in rec.errors))
    assert not rec.net_connected()


# ---------------------------------------------------------------- UDP
def udp_cfg(bind_port, remote_port, reply=False, remote_host="127.0.0.1"):
    c = AppConfig()
    c.network.mode = MODE_UDP
    c.network.udp_bind_ip = "127.0.0.1"
    c.network.udp_bind_port = bind_port
    c.network.udp_remote_host = remote_host
    c.network.udp_remote_port = remote_port
    c.network.udp_reply_to_last_sender = reply
    return c


def udp_sock():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.settimeout(3)
    return s


def test_udp_unicast_bidirectional(make_bridge):
    peer = udp_sock()
    try:
        bind_port = free_port(socket.SOCK_DGRAM)
        eng, mock, rec = make_bridge(udp_cfg(bind_port, peer.getsockname()[1]))
        peer.sendto(b"dgram-in", ("127.0.0.1", bind_port))
        assert mock.wait_for_written(8) == b"dgram-in"
        mock.inject(b"dgram-out")
        data, addr = peer.recvfrom(100)
        assert data == b"dgram-out" and addr[1] == bind_port
    finally:
        peer.close()


def test_udp_reply_to_last_sender(make_bridge):
    fixed, a, b = udp_sock(), udp_sock(), udp_sock()
    try:
        bind_port = free_port(socket.SOCK_DGRAM)
        eng, mock, rec = make_bridge(udp_cfg(bind_port, fixed.getsockname()[1], reply=True))
        # before anyone talks to us, data goes to the configured remote
        mock.inject(b"first")
        assert fixed.recvfrom(100)[0] == b"first"
        a.sendto(b"A", ("127.0.0.1", bind_port))
        assert mock.wait_for_written(1) == b"A"
        mock.inject(b"to-a")
        assert a.recvfrom(100)[0] == b"to-a"
        b.sendto(b"B", ("127.0.0.1", bind_port))
        assert mock.wait_for_written(2) == b"AB"
        mock.inject(b"to-b")
        assert b.recvfrom(100)[0] == b"to-b"
    finally:
        for s in (fixed, a, b):
            s.close()


def test_udp_reply_only_without_remote(make_bridge):
    peer = udp_sock()
    try:
        bind_port = free_port(socket.SOCK_DGRAM)
        eng, mock, rec = make_bridge(udp_cfg(bind_port, 0, reply=True, remote_host=""))
        mock.inject(b"lost")
        assert wait_until(lambda: eng.stats().dropped == 4)
        peer.sendto(b"hi", ("127.0.0.1", bind_port))
        assert mock.wait_for_written(2) == b"hi"
        mock.inject(b"reply")
        assert peer.recvfrom(100)[0] == b"reply"
    finally:
        peer.close()
