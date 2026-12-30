# Copyright (C) 2026 mmaarof
# SPDX-License-Identifier: GPL-3.0-or-later

"""Single-instance guard based on QLocalServer.

The first instance listens on a per-user local socket. A second instance
connects, sends ``show`` and exits; the first instance raises its window.
"""

from __future__ import annotations

import getpass
import hashlib
import sys

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from . import APP_NAME


def _server_name() -> str:
    try:
        user = getpass.getuser()
    except Exception:
        user = "user"
    digest = hashlib.sha1(user.encode("utf-8", "replace")).hexdigest()[:10]
    return f"{APP_NAME}-{digest}"


def _allow_foreground() -> None:
    """Let the running instance steal focus (Windows foreground lock)."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ASFW_ANY
        except Exception:
            pass


class SingleInstance(QObject):
    activated = Signal()

    def __init__(self, name: str | None = None, parent=None):
        super().__init__(parent)
        self.name = name or _server_name()
        self._server: QLocalServer | None = None

    def notify_existing(self, timeout_ms: int = 500) -> bool:
        """Return True if another instance is running (and was told to show)."""
        sock = QLocalSocket()
        sock.connectToServer(self.name)
        if not sock.waitForConnected(timeout_ms):
            return False
        _allow_foreground()
        sock.write(b"show\n")
        sock.flush()
        sock.waitForBytesWritten(timeout_ms)
        sock.disconnectFromServer()
        return True

    def listen(self) -> bool:
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not self._server.listen(self.name):
            # Stale socket from a crashed instance (Unix) - remove and retry.
            QLocalServer.removeServer(self.name)
            if not self._server.listen(self.name):
                return False
        self._server.newConnection.connect(self._on_connection)
        return True

    def _on_connection(self) -> None:
        while self._server and self._server.hasPendingConnections():
            conn = self._server.nextPendingConnection()
            conn.readyRead.connect(conn.readAll)
            conn.disconnected.connect(conn.deleteLater)
            self.activated.emit()

    def close(self) -> None:
        if self._server:
            self._server.close()
            self._server = None
