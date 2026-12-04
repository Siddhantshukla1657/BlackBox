import base64
import hashlib
import os

from cryptography.fernet import Fernet
from django.conf import settings


def _get_fernet() -> Fernet:
    raw_key = os.environ.get("BLACKBOX_FERNET_KEY")
    if raw_key:
        return Fernet(raw_key.encode("utf-8"))
    # Deterministic dev/test fallback derived from SECRET_KEY
    digest = hashlib.sha256(settings.SECRET_KEY.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    if not ciphertext:
        return ""
    return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
