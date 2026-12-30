import json

import pytest

from serial_bridge.config import (MODE_TCP_CLIENT, MODE_TCP_SERVER, MODE_UDP, AppConfig,
                                  ConfigError, ConfigManager, is_valid_host, is_valid_ip,
                                  is_valid_port)


def valid() -> AppConfig:
    c = AppConfig()
    c.serial.port = "COM3"
    return c


def test_defaults():
    c = AppConfig()
    assert c.serial.baudrate == 115200 and c.serial.bytesize == 8
    assert c.serial.parity == "None" and c.serial.stopbits == 1.0
    assert c.serial.flow_control == "None"
    assert c.network.mode == MODE_TCP_SERVER and c.network.server_bind_ip == "0.0.0.0"


def test_roundtrip_json():
    c = valid()
    c.serial.baudrate = 921600
    c.serial.parity = "Even"
    c.serial.stopbits = 1.5
    c.network.mode = MODE_UDP
    c.network.udp_reply_to_last_sender = True
    c.ui.hex_view = True
    c2 = AppConfig.from_json(c.to_json())
    assert c2 == c


def test_from_dict_ignores_garbage_and_bad_types():
    c = AppConfig.from_dict({"serial": {"baudrate": "fast", "port": 5, "bytesize": True,
                                        "stopbits": 2, "unknown": 1},
                             "network": "nope", "extra": []})
    assert c.serial.baudrate == 115200
    assert c.serial.port == ""
    assert c.serial.bytesize == 8
    assert c.serial.stopbits == 2.0
    assert c.network.mode == MODE_TCP_SERVER


@pytest.mark.parametrize("text", ["", "{", "null", "[1,2]", '"str"'])
def test_from_json_corrupt(text):
    assert AppConfig.from_json(text) == AppConfig()


def test_valid_config_passes():
    for mode in (MODE_TCP_SERVER, MODE_TCP_CLIENT, MODE_UDP):
        c = valid()
        c.network.mode = mode
        assert c.validate() == []


@pytest.mark.parametrize("field,value", [
    ("port", ""), ("port", "   "), ("baudrate", 0), ("baudrate", 10_000_000),
    ("baudrate", -9600), ("baudrate", "9600"), ("bytesize", 9), ("parity", "Weird"),
    ("stopbits", 3.0), ("flow_control", "Magic"),
])
def test_invalid_serial(field, value):
    c = valid()
    setattr(c.serial, field, value)
    assert c.validate()
    with pytest.raises(ConfigError):
        c.ensure_valid()


@pytest.mark.parametrize("field,value", [
    ("server_bind_ip", "999.1.1.1"), ("server_bind_ip", "abc"), ("server_port", 0),
    ("server_port", 70000), ("server_max_clients", 0),
])
def test_invalid_tcp_server(field, value):
    c = valid()
    setattr(c.network, field, value)
    assert c.validate()


@pytest.mark.parametrize("field,value", [
    ("client_host", ""), ("client_host", "256.256.1.1"), ("client_host", "bad host!"),
    ("client_port", 0), ("client_port", 65536), ("client_retry_interval", 0),
])
def test_invalid_tcp_client(field, value):
    c = valid()
    c.network.mode = MODE_TCP_CLIENT
    setattr(c.network, field, value)
    assert c.validate()


def test_invalid_udp():
    c = valid()
    c.network.mode = MODE_UDP
    c.network.udp_bind_ip = "1.2.3"
    c.network.udp_remote_port = 0
    errs = c.validate()
    assert len(errs) == 2


def test_udp_remote_optional_with_reply_to_last_sender():
    c = valid()
    c.network.mode = MODE_UDP
    c.network.udp_remote_host = ""
    assert c.validate()
    c.network.udp_reply_to_last_sender = True
    assert c.validate() == []


def test_invalid_mode():
    c = valid()
    c.network.mode = "SCTP"
    assert c.validate()


def test_helpers():
    assert is_valid_ip("127.0.0.1") and is_valid_ip("::1") and not is_valid_ip("1.2.3.4.5")
    assert is_valid_host("plc-01.local") and is_valid_host("10.0.0.1")
    assert not is_valid_host("10.0.0") and not is_valid_host("a b")
    assert is_valid_port(1) and is_valid_port(65535)
    assert not is_valid_port(0) and not is_valid_port(True) and not is_valid_port("80")


def test_manager_save_load(tmp_path):
    path = tmp_path / "sub" / "config.json"
    mgr = ConfigManager(path)
    assert mgr.load() == AppConfig()  # missing file -> defaults
    c = valid()
    c.serial.baudrate = 57600
    mgr.save(c)
    assert json.loads(path.read_text())["serial"]["baudrate"] == 57600
    assert mgr.load() == c
    assert list(path.parent.glob("*.tmp")) == []


def test_manager_corrupt_file(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{not json")
    assert ConfigManager(path).load() == AppConfig()


def test_default_path_uses_localappdata(monkeypatch, tmp_path):
    import serial_bridge.config as cfg
    monkeypatch.setattr(cfg.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert ConfigManager().path == tmp_path / "SerialToEthernetBridge" / "config.json"
