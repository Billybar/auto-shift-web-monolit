"""
Encrypts the passwords AutoShift saves for external systems (Yalam), so a copy of the database alone
doesn't reveal them. The key is EXTERNAL_CREDENTIALS_KEY (config checks it at startup, and requires it
in production); outside production an empty one falls back to a key derived from SECRET_KEY.
"""
import base64
import hashlib
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from app.core import config


class UnreadableSecret(Exception):
    """A saved secret that the current key can't decrypt (the key changed, or the value is corrupt)."""


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    if config.EXTERNAL_CREDENTIALS_KEY:
        return Fernet(config.EXTERNAL_CREDENTIALS_KEY.encode())
    # A key of its own, so it isn't the JWT signing key itself
    digest = hashlib.sha256(b"autoshift-external-credentials:" + config.SECRET_KEY.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plain: str) -> str:
    """Encrypts a password for storage."""
    return _fernet().encrypt(plain.encode()).decode()


def decrypt_secret(token: str) -> str:
    """Decrypts a stored password. Raises UnreadableSecret when the current key can't read it."""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as e:
        raise UnreadableSecret() from e
