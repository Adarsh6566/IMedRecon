"""Deterministic random numbers that depend on nothing but the standard library's SHA-256.

`random.Random` guarantees the stream of `random()` but not the algorithms of `choice`, `shuffle` or `randrange` across Python
versions. The generator must reproduce byte for byte (specification 7.1), so every draw here is defined by the code in this file:
the k-th 64-bit word of a stream is the first 8 bytes of SHA-256(key || k), and each helper is a documented function of those words.
"""
import hashlib

_TWO64 = 1 << 64


class DetRng:
    def __init__(self, seed, *stream):
        self.seed = int(seed)
        self.stream = tuple(str(s) for s in stream)
        self._key = hashlib.sha256(("%d|%s" % (self.seed, "|".join(self.stream))).encode("utf-8")).digest()
        self._ctr = 0

    def child(self, *stream):
        """An independent stream derived from this one's identity (not from its position), so adding draws elsewhere never shifts it."""
        return DetRng(self.seed, *self.stream, *stream)

    def _word(self):
        h = hashlib.sha256(self._key + self._ctr.to_bytes(8, "big")).digest()
        self._ctr += 1
        return int.from_bytes(h[:8], "big")

    def random(self):
        """Uniform float in [0, 1) with 53 random bits."""
        return (self._word() >> 11) / float(1 << 53)

    def chance(self, p):
        return self.random() < p

    def randint(self, a, b):
        """Uniform integer in [a, b] (inclusive), by rejection sampling so that it is exactly uniform."""
        n = b - a + 1
        if n <= 0:
            raise ValueError("empty range")
        limit = _TWO64 - (_TWO64 % n)
        while True:
            x = self._word()
            if x < limit:
                return a + x % n

    def choice(self, seq):
        return seq[self.randint(0, len(seq) - 1)]

    def weighted(self, items):
        """items: list of (value, weight >= 0). Returns a value with probability proportional to its weight."""
        total = float(sum(w for _, w in items))
        r = self.random() * total
        acc = 0.0
        for value, w in items:
            acc += w
            if r < acc:
                return value
        return items[-1][0]

    def shuffled(self, seq):
        """A new list: Fisher-Yates shuffle driven by randint."""
        out = list(seq)
        for i in range(len(out) - 1, 0, -1):
            j = self.randint(0, i)
            out[i], out[j] = out[j], out[i]
        return out
