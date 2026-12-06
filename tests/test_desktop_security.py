import pytest

from app.desktop_security import request_is_authorized, validate_desktop_configuration


TOKEN = "a" * 64


def test_desktop_request_accepts_matching_loopback_host_origin_and_token():
    assert request_is_authorized(
        host="127.0.0.1:43127",
        origin="http://127.0.0.1:43127",
        token=TOKEN,
        expected_port="43127",
        expected_token=TOKEN,
    )


@pytest.mark.parametrize(
    "host,origin,token",
    [
        ("localhost:43127", "http://127.0.0.1:43127", TOKEN),
        ("127.0.0.1:43127", "https://127.0.0.1:43127", TOKEN),
        ("127.0.0.1:43127", "http://evil.example", TOKEN),
        ("127.0.0.1:43127", "http://127.0.0.1:43127", "b" * 64),
        ("127.0.0.1:43128", "http://127.0.0.1:43127", TOKEN),
        (None, "http://127.0.0.1:43127", TOKEN),
    ],
)
def test_desktop_request_rejects_invalid_host_origin_or_token(host, origin, token):
    assert not request_is_authorized(
        host=host,
        origin=origin,
        token=token,
        expected_port="43127",
        expected_token=TOKEN,
    )


def test_desktop_configuration_requires_random_token(monkeypatch):
    monkeypatch.setenv("UNFOLD_DESKTOP_PORT", "43127")
    monkeypatch.setenv("UNFOLD_LOCAL_AUTH_TOKEN", TOKEN)
    assert validate_desktop_configuration() == ("43127", TOKEN)


@pytest.mark.parametrize("token", ["", "short", "g" * 64])
def test_desktop_configuration_fails_closed_for_invalid_token(monkeypatch, token):
    monkeypatch.setenv("UNFOLD_DESKTOP_PORT", "43127")
    monkeypatch.setenv("UNFOLD_LOCAL_AUTH_TOKEN", token)
    with pytest.raises(RuntimeError):
        validate_desktop_configuration()
