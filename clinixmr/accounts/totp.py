"""TOTP (RFC 6238, HMAC-SHA1, 30 s, 6 digits) and recovery codes. Standard library only.

`verify` accepts the current step and one step either side (clock drift) and returns the matched step; the caller stores it and refuses any step that is not newer (no replay).
"""
import base64
import hashlib
import hmac
import os
import secrets
import struct
import time
from urllib.parse import quote

STEP = 30
DIGITS = 6
WINDOW = 1
RECOVERY_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"       # no look-alikes (i, l, o, 0, 1)
RECOVERY_GROUPS, RECOVERY_GROUP_LEN = 4, 4                  # 16 symbols from 31 -> about 79 bits
RECOVERY_COUNT = 10


def new_secret():
    return base64.b32encode(os.urandom(20)).decode().rstrip("=")


def _key(secret):
    s = secret.strip().replace(" ", "").upper()
    return base64.b32decode(s + "=" * (-len(s) % 8))


def hotp(secret, counter, digits=DIGITS):
    mac = hmac.new(_key(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    value = (struct.unpack(">I", mac[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(value).zfill(digits)


def _now():
    return time.time()


def step_at(now=None):
    return int((_now() if now is None else now) // STEP)


def normalise_code(text):
    return "".join(ch for ch in (text or "") if not ch.isspace())


def looks_like_totp(text):
    """Exactly six ASCII digits. (`str.isdigit` also accepts other scripts' digits, which would crash a byte-wise comparison.)"""
    t = normalise_code(text)
    return len(t) == DIGITS and t.isascii() and t.isdigit()


def verify(secret, code, last_step=0, now=None):
    """The matched time step, or None. A step at or before `last_step` never matches. Every candidate is compared in constant time before the answer is chosen."""
    code = normalise_code(code)
    if not looks_like_totp(code):
        return None
    current, matched = step_at(now), None
    for step in range(current - WINDOW, current + WINDOW + 1):
        if hmac.compare_digest(hotp(secret, step), code) and step > last_step:
            matched = step if matched is None else max(matched, step)
    return matched


def provisioning_uri(secret, account, issuer="IMedRecon"):
    return "otpauth://totp/%s:%s?secret=%s&issuer=%s&algorithm=SHA1&digits=%d&period=%d" % (quote(issuer), quote(account), secret, quote(issuer), DIGITS, STEP)


def new_recovery_codes(count=RECOVERY_COUNT):
    return ["-".join("".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(RECOVERY_GROUP_LEN)) for _ in range(RECOVERY_GROUPS)) for _ in range(count)]


def normalise_recovery(text):
    return "".join(ch for ch in (text or "").lower() if ch.isalnum())


def looks_like_recovery(text):
    n = normalise_recovery(text)
    return len(n) == RECOVERY_GROUPS * RECOVERY_GROUP_LEN and all(c in RECOVERY_ALPHABET for c in n)
