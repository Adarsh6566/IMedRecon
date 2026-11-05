"""Deterministic byte stream from SHA-256 (the same construction as imedrecon.rng.DetRng): block k of a stream is SHA-256(key || k)."""
import hashlib


def det_bytes(n: int, seed, *stream) -> bytes:
    key = hashlib.sha256(("%d|%s" % (int(seed), "|".join(str(s) for s in stream))).encode("utf-8")).digest()
    out = bytearray()
    k = 0
    while len(out) < n:
        out += hashlib.sha256(key + k.to_bytes(8, "big")).digest()
        k += 1
    return bytes(out[:n])


def det_uniform(seed, *stream) -> float:
    """Uniform float in [0, 1) from the stream (53 bits)."""
    b = det_bytes(8, seed, *stream)
    return (int.from_bytes(b, "big") >> 11) / float(1 << 53)


def det_range(lo: float, hi: float, seed, *stream) -> float:
    return lo + (hi - lo) * det_uniform(seed, *stream)


def det_choice(seq, seed, *stream):
    return seq[int(det_uniform(seed, *stream) * len(seq)) % len(seq)]
