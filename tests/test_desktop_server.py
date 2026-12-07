import pytest
from scripts.desktop_server import _port

def test_desktop_port_accepts_valid_loopback_port(monkeypatch):
    monkeypatch.setenv("UNFOLD_DESKTOP_PORT", "43127")
    assert _port() == 43127

@pytest.mark.parametrize("value", ["", "abc", "0", "80", "65536", "-1"])
def test_desktop_port_rejects_invalid_values(monkeypatch, value):
    monkeypatch.setenv("UNFOLD_DESKTOP_PORT", value)
    with pytest.raises(RuntimeError):
        _port()
