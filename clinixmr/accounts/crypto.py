"""Encryption of small secrets at rest (the TOTP secret): AES-256-GCM from the `cryptography` package.

Token format, version 2:  ``v2.<key id>.<urlsafe-base64(nonce(12) || ciphertext || tag(16))>``

* **Key**: each configured key (``CLINIXMR_FIELD_KEYS``, urlsafe base64, at least 32 bytes) is expanded with HKDF-SHA256 into an AES-256 key; the *key id* is a short, non-secret
  fingerprint of the configured key, so decryption goes straight to the right key and an unknown key is reported as such.
* **Nonce**: 96 random bits from the operating system for every message, stored in the token. Random 96-bit nonces are safe for far more messages than this application will ever
  encrypt under one key (a few per user; the bound is about 2^32 per key). Rotate keys long before that.
* **Authenticated metadata (AAD)**: the format version, the key id, the purpose (``totp-secret``) and the context (the user id). Moving a token to another user, another purpose,
  another key id or another format fails authentication.
* **Rotation**: the first key encrypts; every listed key decrypts. `needs_rewrite` says whether a stored token should be re-encrypted (an old format or a non-primary key);
  ``manage.py rotate_field_keys`` does that for all stored secrets, verifying each result before writing it, and a successful sign-in upgrades the user's own secret.
* **Version 1** (the hand-assembled HMAC construction used on Day 3) is still *readable* so that no enrolled authenticator is invalidated by the upgrade; it is never written.
  Remove `_decrypt_v1` once ``rotate_field_keys --check`` reports no version 1 tokens anywhere.
"""
import base64
import hashlib
import hmac
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

VERSION = "v2"
NONCE = 12
PURPOSE_TOTP = "totp-secret"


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
    if len({key_id(k) for k in keys}) != len(keys):
        raise ImproperlyConfigured("CLINIXMR_FIELD_KEYS lists the same key twice")
    return keys


def generate_key():
    return base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")


def key_id(raw):
    """A public fingerprint of a configured key (32 bits; identifies, does not weaken)."""
    return hashlib.sha256(b"clinixmr/field/keyid\x00" + raw).digest()[:4].hex()


def _aes_key(raw):
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"clinixmr/field/v2/aes-256-gcm").derive(raw)


def _aad(kid, purpose, context):
    return b"clinixmr/field/v2\x00" + kid.encode("ascii") + b"\x00" + purpose.encode("utf-8") + b"\x00" + context


def encrypt(plaintext: bytes, context: bytes = b"", purpose: str = PURPOSE_TOTP) -> str:
    raw = configured_keys()[0]
    kid = key_id(raw)
    nonce = os.urandom(NONCE)
    blob = AESGCM(_aes_key(raw)).encrypt(nonce, plaintext, _aad(kid, purpose, context))
    return "%s.%s.%s" % (VERSION, kid, base64.urlsafe_b64encode(nonce + blob).decode().rstrip("="))


def decrypt(token: str, context: bytes = b"", purpose: str = PURPOSE_TOTP) -> bytes:
    try:
        version = token.split(".", 1)[0]
    except AttributeError:
        raise DecryptionError("malformed token")
    if version == "v1":
        return _decrypt_v1(token, context)
    if version != VERSION:
        raise DecryptionError("malformed token")
    try:
        _, kid, blob = token.split(".", 2)
        raw = _b64d(blob)
    except ValueError:
        raise DecryptionError("malformed token")
    if len(raw) < NONCE + 16:
        raise DecryptionError("malformed token")
    key = next((k for k in configured_keys() if key_id(k) == kid), None)
    if key is None:
        raise DecryptionError("unknown key")
    try:
        return AESGCM(_aes_key(key)).decrypt(raw[:NONCE], raw[NONCE:], _aad(kid, purpose, context))
    except InvalidTag:
        raise DecryptionError("authentication failed")


def needs_rewrite(token: str) -> bool:
    """True if this token is in an old format or under a key that is not the current one."""
    if not isinstance(token, str) or not token.startswith(VERSION + "."):
        return True
    parts = token.split(".", 2)
    return len(parts) != 3 or parts[1] != key_id(configured_keys()[0])


def reencrypt(token: str, context: bytes = b"", purpose: str = PURPOSE_TOTP) -> str:
    """Decrypt with any configured key / either format and encrypt under the current key. The result is decrypted again and compared before it is returned."""
    plain = decrypt(token, context, purpose)
    fresh = encrypt(plain, context, purpose)
    if decrypt(fresh, context, purpose) != plain:
        raise DecryptionError("re-encryption did not round-trip")
    return fresh


# ------------------------------------------------------------------ version 1 (read only)


def _decrypt_v1(token, aad):
    """The Day-3 construction: HMAC-SHA256 counter keystream, encrypt-then-MAC, tag over version|len(aad)|aad|nonce|ciphertext. Read-only; see the module docstring."""
    try:
        blob = _b64d(token.split(".", 1)[1])
    except (ValueError, IndexError):
        raise DecryptionError("malformed token")
    if len(blob) < 16 + 32:
        raise DecryptionError("malformed token")
    nonce, body, tag = blob[:16], blob[16:-32], blob[-32:]
    for raw in configured_keys():
        enc_key = hmac.new(raw, b"clinixmr-enc-v1", hashlib.sha256).digest()
        mac_key = hmac.new(raw, b"clinixmr-mac-v1", hashlib.sha256).digest()
        expect = hmac.new(mac_key, b"v1" + len(aad).to_bytes(4, "big") + aad + nonce + body, hashlib.sha256).digest()
        if hmac.compare_digest(expect, tag):
            stream, counter = bytearray(), 0
            while len(stream) < len(body):
                stream += hmac.new(enc_key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
                counter += 1
            return bytes(a ^ b for a, b in zip(body, stream))
    raise DecryptionError("authentication failed")
