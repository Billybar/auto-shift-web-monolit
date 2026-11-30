"""The startup check of EXTERNAL_CREDENTIALS_KEY (app/core/config.py)."""
import pytest
from cryptography.fernet import Fernet

from app.core.config import _check_credentials_key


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
