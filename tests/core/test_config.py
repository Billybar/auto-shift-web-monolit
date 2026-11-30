"""The startup checks of EXTERNAL_CREDENTIALS_KEY and YALAM_PROXY_URL (app/core/config.py)."""
import pytest
from cryptography.fernet import Fernet

from app.core.config import _check_credentials_key, _check_proxy_url


def test_a_valid_key_passes_in_production():
    _check_credentials_key(Fernet.generate_key().decode(), "production", demo_mode=False)


@pytest.mark.parametrize("key", ["not-a-key", "c2hvcnQ=", "!" * 44])
def test_a_malformed_key_stops_the_app_anywhere(key):
    with pytest.raises(RuntimeError, match="not a valid Fernet key"):
        _check_credentials_key(key, "development", demo_mode=False)


def test_production_refuses_to_start_without_a_key():
    with pytest.raises(RuntimeError, match="not set"):
        _check_credentials_key("", "production", demo_mode=False)


@pytest.mark.parametrize("environment, demo_mode", [("production", True), ("development", False)])
def test_the_demo_and_development_may_derive_the_key(environment, demo_mode):
    _check_credentials_key("", environment, demo_mode=demo_mode)


@pytest.mark.parametrize("url", ["", "http://user:secret@1.2.3.4:8888", "https://proxy.example.co.il"])
def test_an_empty_or_http_proxy_url_passes(url):
    _check_proxy_url(url)


@pytest.mark.parametrize("url", [
    "socks5://user:secret@1.2.3.4:1080",
    "1.2.3.4:8888",
    "http://user:secret@:8888",
    "http://user:secret@1.2.3.4:port",
    "not a url",
])
def test_a_malformed_proxy_url_stops_the_app_without_showing_it(url):
    with pytest.raises(RuntimeError, match="YALAM_PROXY_URL") as caught:
        _check_proxy_url(url)
    assert "secret" not in str(caught.value)
