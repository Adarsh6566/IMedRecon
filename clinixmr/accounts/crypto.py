"""Encryption of small secrets at rest (the TOTP secret). Standard library only.

STOPGAP, CHOSEN DELIBERATELY: the project has no `cryptography` dependency and adding one needs the owner's approval. This module is therefore a small encrypt-then-MAC construction
built from HMAC-SHA256 only (a counter-mode keystream from HMAC-SHA256 under a key derived for encryption, a separate derived key for the MAC, a random 128-bit nonce per message,
the user id bound in as associated data, constant-time tag check, versioned token, several keys for rotation). It is sound under the standard assumption that HMAC-SHA256 is a PRF,
but it is hand-assembled; replacing it with AES-256-GCM or Fernet from `cryptography` is a one-function change (`encrypt` / `decrypt`) and should be done once the dependency is approved.
Token format: ``v1.<urlsafe-base64(nonce || ciphertext || tag)>``. A wrong key, wrong associated data or any modification fails with `DecryptionError`.
"""
import base64
import hashlib
import hmac
import os

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

VERSION = "v1"
NONCE = 16
TAG = 32


class DecryptionError(Exception):
    pass


def _b64d(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def configured_keys():
    """Raw key bytes, newest first. Production must set CLINIXMR_FIELD_KEYS (checked by settings.prod); development derives one from SECRET_KEY so that the feature works without setup."""
    keys = []
    for item in getattr(settings, "FIELD_ENCRYPTION_KEYS", []):
        try:
            raw = _b64d(item)
        except Exception as exc:                                              # noqa: BLE001
            raise ImproperlyConfigured("CLINIXMR_FIELD_KEYS entries must be urlsafe base64") from exc
        if len(raw) < 32:
            raise ImproperlyConfigured("each field key must decode to at least 32 bytes")
        keys.append(raw)
    if not keys:
        if not getattr(settings, "ALLOW_DERIVED_FIELD_KEY", False):
            raise ImproperlyConfigured("CLINIXMR_FIELD_KEYS is required")
        keys.append(hmac.new(settings.SECRET_KEY.encode("utf-8"), b"clinixmr-derived-field-key", hashlib.sha256).digest())
    return keys


def generate_key():
    return base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")


def _subkeys(raw):
    return hmac.new(raw, b"clinixmr-enc-" + VERSION.encode(), hashlib.sha256).digest(), hmac.new(raw, b"clinixmr-mac-" + VERSION.encode(), hashlib.sha256).digest()


def _stream(enc_key, nonce, n):
    out = bytearray()
    counter = 0
    while len(out) < n:
        out += hmac.new(enc_key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
        counter += 1
    return bytes(out[:n])


def encrypt(plaintext: bytes, aad: bytes = b"") -> str:
    enc_key, mac_key = _subkeys(configured_keys()[0])
    nonce = os.urandom(NONCE)
    body = bytes(a ^ b for a, b in zip(plaintext, _stream(enc_key, nonce, len(plaintext))))
    tag = hmac.new(mac_key, VERSION.encode() + len(aad).to_bytes(4, "big") + aad + nonce + body, hashlib.sha256).digest()
    return VERSION + "." + base64.urlsafe_b64encode(nonce + body + tag).decode().rstrip("=")


def decrypt(token: str, aad: bytes = b"") -> bytes:
    try:
        version, blob = token.split(".", 1)
        raw = _b64d(blob)
    except (ValueError, AttributeError):
        raise DecryptionError("malformed token")
    if version != VERSION or len(raw) < NONCE + TAG:
        raise DecryptionError("malformed token")
    nonce, body, tag = raw[:NONCE], raw[NONCE:-TAG], raw[-TAG:]
    for key in configured_keys():                                              # newest first; old keys still decrypt after a rotation
        enc_key, mac_key = _subkeys(key)
        expect = hmac.new(mac_key, VERSION.encode() + len(aad).to_bytes(4, "big") + aad + nonce + body, hashlib.sha256).digest()
        if hmac.compare_digest(expect, tag):
            return bytes(a ^ b for a, b in zip(body, _stream(enc_key, nonce, len(body))))
    raise DecryptionError("authentication failed")
