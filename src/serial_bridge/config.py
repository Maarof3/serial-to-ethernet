# Copyright (C) 2026 mmaarof
# SPDX-License-Identifier: GPL-3.0-or-later

"""Configuration model, validation and persistence.

Config is stored in ``%LOCALAPPDATA%\\SerialToEthernetBridge\\config.json`` on
Windows (``~/.config/SerialToEthernetBridge`` elsewhere) and never next to
the executable.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import sys
import tempfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from . import APP_NAME

log = logging.getLogger(__name__)

BAUD_PRESETS = [9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600]
DATA_BITS = [5, 6, 7, 8]
PARITIES = ["None", "Even", "Odd", "Mark", "Space"]
STOP_BITS = [1.0, 1.5, 2.0]
FLOW_CONTROLS = ["None", "RTS/CTS", "XON/XOFF", "DSR/DTR"]

MODE_TCP_SERVER = "TCP Server"
MODE_TCP_CLIENT = "TCP Client"
MODE_UDP = "UDP"
MODES = [MODE_TCP_SERVER, MODE_TCP_CLIENT, MODE_UDP]

MIN_BAUD, MAX_BAUD = 50, 4_000_000
_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)"
    r"(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.?$"
)


class ConfigError(ValueError):
    """Raised when a configuration is invalid. ``errors`` lists every problem."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


def is_valid_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except (ValueError, TypeError):
        return False


def is_valid_host(value: str) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    value = value.strip()
    if is_valid_ip(value):
        return True
    # Reject things that look like (broken) dotted IPv4 addresses.
    if re.fullmatch(r"[0-9.]+", value):
        return False
    return bool(_HOSTNAME_RE.match(value))


def is_valid_port(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 65535


@dataclass
class SerialConfig:
    port: str = ""
    baudrate: int = 115200
    bytesize: int = 8
    parity: str = "None"
    stopbits: float = 1.0
    flow_control: str = "None"

    def validate(self) -> list[str]:
        errs = []
        if not isinstance(self.port, str) or not self.port.strip():
            errs.append("Serial port must be selected")
        if (not isinstance(self.baudrate, int) or isinstance(self.baudrate, bool)
                or not MIN_BAUD <= self.baudrate <= MAX_BAUD):
            errs.append(f"Baudrate must be an integer between {MIN_BAUD} and {MAX_BAUD}")
        if self.bytesize not in DATA_BITS:
            errs.append("Data bits must be one of 5, 6, 7, 8")
        if self.parity not in PARITIES:
            errs.append(f"Parity must be one of {', '.join(PARITIES)}")
        if self.stopbits not in STOP_BITS:
            errs.append("Stop bits must be one of 1, 1.5, 2")
        if self.flow_control not in FLOW_CONTROLS:
            errs.append(f"Flow control must be one of {', '.join(FLOW_CONTROLS)}")
        return errs


@dataclass
class NetworkConfig:
    mode: str = MODE_TCP_SERVER
    # TCP server
    server_bind_ip: str = "0.0.0.0"
    server_port: int = 5000
    server_multi_client: bool = False
    server_max_clients: int = 8
    # TCP client
    client_host: str = "127.0.0.1"
    client_port: int = 5000
    client_auto_reconnect: bool = True
    client_retry_interval: float = 3.0
    # UDP
    udp_bind_ip: str = "0.0.0.0"
    udp_bind_port: int = 5001
    udp_remote_host: str = "127.0.0.1"
    udp_remote_port: int = 5002
    udp_reply_to_last_sender: bool = False

    def validate(self) -> list[str]:
        errs = []
        if self.mode not in MODES:
            errs.append(f"Mode must be one of {', '.join(MODES)}")
            return errs
        if self.mode == MODE_TCP_SERVER:
            if not is_valid_ip(self.server_bind_ip):
                errs.append(f"Invalid bind IP address: {self.server_bind_ip!r}")
            if not is_valid_port(self.server_port):
                errs.append("Listen port must be between 1 and 65535")
            if (not isinstance(self.server_max_clients, int)
                    or not 1 <= self.server_max_clients <= 64):
                errs.append("Max clients must be between 1 and 64")
        elif self.mode == MODE_TCP_CLIENT:
            if not is_valid_host(self.client_host):
                errs.append(f"Invalid remote host: {self.client_host!r}")
            if not is_valid_port(self.client_port):
                errs.append("Remote port must be between 1 and 65535")
            if (not isinstance(self.client_retry_interval, (int, float))
                    or not 0.1 <= self.client_retry_interval <= 3600):
                errs.append("Retry interval must be between 0.1 and 3600 seconds")
        else:
            if not is_valid_ip(self.udp_bind_ip):
                errs.append(f"Invalid UDP bind IP address: {self.udp_bind_ip!r}")
            if not (is_valid_port(self.udp_bind_port) or self.udp_bind_port == 0):
                errs.append("UDP local port must be between 0 and 65535")
            remote_given = bool(str(self.udp_remote_host).strip())
            if remote_given or not self.udp_reply_to_last_sender:
                if not is_valid_host(self.udp_remote_host):
                    errs.append(f"Invalid UDP remote host: {self.udp_remote_host!r}")
                if not is_valid_port(self.udp_remote_port):
                    errs.append("UDP remote port must be between 1 and 65535")
        return errs


@dataclass
class UiConfig:
    hex_view: bool = False
    monitor_enabled: bool = True
    geometry: str = ""


@dataclass
class AppConfig:
    serial: SerialConfig = field(default_factory=SerialConfig)
    network: NetworkConfig = field(default_factory=NetworkConfig)
    ui: UiConfig = field(default_factory=UiConfig)

    def validate(self) -> list[str]:
        return self.serial.validate() + self.network.validate()

    def ensure_valid(self) -> None:
        errs = self.validate()
        if errs:
            raise ConfigError(errs)

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    @classmethod
    def from_dict(cls, data: Any) -> "AppConfig":
        """Build a config from a dict, ignoring unknown keys and wrongly-typed
        values (which fall back to defaults). Never raises on bad input."""
        if not isinstance(data, dict):
            return cls()
        return cls(
            serial=_load_section(SerialConfig, data.get("serial")),
            network=_load_section(NetworkConfig, data.get("network")),
            ui=_load_section(UiConfig, data.get("ui")),
        )

    @classmethod
    def from_json(cls, text: str) -> "AppConfig":
        try:
            return cls.from_dict(json.loads(text))
        except (json.JSONDecodeError, TypeError):
            return cls()


def _load_section(klass, data):
    obj = klass()
    if not isinstance(data, dict):
        return obj
    for f in fields(klass):
        if f.name not in data:
            continue
        default = getattr(obj, f.name)
        value = data[f.name]
        if isinstance(default, bool):
            ok = isinstance(value, bool)
        elif isinstance(default, float):
            ok = isinstance(value, (int, float)) and not isinstance(value, bool)
            value = float(value) if ok else value
        elif isinstance(default, int):
            ok = isinstance(value, int) and not isinstance(value, bool)
        else:
            ok = isinstance(value, type(default))
        if ok:
            setattr(obj, f.name, value)
    return obj


def default_config_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / APP_NAME


class ConfigManager:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else default_config_dir() / "config.json"

    def load(self) -> AppConfig:
        try:
            return AppConfig.from_json(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return AppConfig()
        except OSError as exc:
            log.warning("Could not read config %s: %s", self.path, exc)
            return AppConfig()

    def save(self, config: AppConfig) -> None:
        """Atomically write the config (temp file + replace)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(config.to_json())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
