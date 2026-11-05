"""Synthetic speech: offline Windows SAPI text-to-speech (batch, one PowerShell process), composition of a dictation file with known per-line time spans, and controlled
seeded degradations in pure Python (array/wave only)."""
from __future__ import annotations

import array
import hashlib
import json
import math
import os
import subprocess
import wave

from .detbytes import det_bytes
from .profiles import GAP_SECONDS, LEAD_SECONDS, TAIL_SECONDS

RATE = 22050

_SCRIPT = r"""
Add-Type -AssemblyName System.Speech
$items = Get-Content -Raw -Encoding UTF8 -Path $env:IMRBENCH_ITEMS | ConvertFrom-Json
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
foreach ($it in $items) {
  $s.SelectVoice($it.voice)
  $s.Rate = [int]$it.rate
  $s.SetOutputToWaveFile($it.out)
  $s.Speak($it.text)
}
$s.Dispose()
"""


def synthesize_batch(items: list, work_dir: str) -> None:
    """items: [{"out": wav path, "text": str, "voice": SAPI voice name, "rate": int}]. Raises if the engine is missing or fails."""
    os.makedirs(work_dir, exist_ok=True)
    listing = os.path.join(work_dir, "_tts_items.json")
    script = os.path.join(work_dir, "_tts.ps1")
    with open(listing, "w", encoding="utf-8") as fh:
        json.dump(items, fh)
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(_SCRIPT)
    env = dict(os.environ, IMRBENCH_ITEMS=os.path.abspath(listing))
    run = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script], capture_output=True, env=env, timeout=1800)
    if run.returncode != 0:
        raise RuntimeError("speech synthesis failed: %s" % run.stderr.decode("utf-8", "replace")[:400])


def read_wav(path: str) -> array.array:
    with wave.open(path, "rb") as w:
        if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, RATE):
            raise ValueError("unexpected WAV format %s" % (w.getparams(),))
        a = array.array("h")
        a.frombytes(w.readframes(w.getnframes()))
        return a


def write_wav(path: str, samples: array.array) -> str:
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.tobytes())
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def compose(line_wavs: list) -> tuple:
    """Concatenate line recordings with lead, gap and tail silence. Returns (samples, [(t_start, t_end) per line]) with times in seconds on the composed timeline."""
    out = array.array("h")
    spans = []
    out.extend([0] * int(LEAD_SECONDS * RATE))
    for i, a in enumerate(line_wavs):
        if i:
            out.extend([0] * int(GAP_SECONDS * RATE))
        t0 = len(out) / RATE
        out.extend(a)
        spans.append((round(t0, 3), round(len(out) / RATE, 3)))
    out.extend([0] * int(TAIL_SECONDS * RATE))
    return out, spans


def _clamp(v):
    return -32768 if v < -32768 else 32767 if v > 32767 else int(v)


def telephone(x: array.array) -> array.array:
    """Band-limit to roughly 300-3400 Hz: decimate to 8 kHz with averaging, interpolate back, first-order high-pass at about 300 Hz."""
    n = len(x)
    step = RATE / 8000.0
    m = int(n / step)
    low = []
    for i in range(m):
        a, b = int(i * step), max(int(i * step) + 1, int((i + 1) * step))
        seg = x[a:b]
        low.append(sum(seg) / len(seg))
    y = array.array("h", [0] * n)
    for j in range(n):
        pos = j / step
        i = int(pos)
        if i + 1 >= m:
            y[j] = _clamp(low[min(i, m - 1)])
        else:
            f = pos - i
            y[j] = _clamp(low[i] * (1 - f) + low[i + 1] * f)
    a = 0.921                                                   # first-order RC high-pass, corner about 300 Hz at 22.05 kHz
    out = array.array("h", [0] * n)
    prev_x = prev_y = 0.0
    for j in range(n):
        v = a * (prev_y + y[j] - prev_x)
        prev_x, prev_y = y[j], v
        out[j] = _clamp(v)
    return out


def echo(x: array.array, gain: float) -> array.array:
    d1, d2 = int(0.070 * RATE), int(0.140 * RATE)
    y = array.array("h", x)
    for j in range(len(x)):
        v = x[j]
        if j >= d1:
            v += gain * x[j - d1]
        if j >= d2:
            v += gain * 0.5 * x[j - d2]
        y[j] = _clamp(v)
    return y


def add_noise(x: array.array, snr_db: float, seed, item_id: str, profile: str) -> array.array:
    nz = [v for v in x if v]
    rms = math.sqrt(sum(v * v for v in nz) / len(nz)) if nz else 1000.0
    sigma = rms / (10 ** (snr_db / 20.0))
    raw = det_bytes(4 * len(x), seed, "anoise", item_id, profile)
    k = sigma / 147.8                                           # sum of four uniform bytes has sigma about 147.8
    y = array.array("h", x)
    for j in range(len(x)):
        b = raw[4 * j:4 * j + 4]
        y[j] = _clamp(x[j] + (b[0] + b[1] + b[2] + b[3] - 510) * k)
    return y


def clip(x: array.array, gain: float) -> array.array:
    return array.array("h", [_clamp(v * gain) for v in x])


def degrade(x: array.array, params: dict, seed, item_id: str, profile: str) -> array.array:
    y = x
    if params["telephone"]:
        y = telephone(y)
    if params["echo"]:
        y = echo(y, params["echo"])
    if params["clip"] != 1.0:
        y = clip(y, params["clip"])
    if params["snr_db"] is not None:
        y = add_noise(y, params["snr_db"], seed, item_id, profile)
    return y


def control_clip(kind: str, seconds: float, seed, item_id: str) -> array.array:
    n = int(seconds * RATE)
    if kind == "silence":
        return array.array("h", [0] * n)
    sigma = {"room_tone": 150.0, "noise": 800.0}[kind]
    raw = det_bytes(4 * n, seed, "control", item_id, kind)
    k = sigma / 147.8
    return array.array("h", [_clamp((raw[4 * j] + raw[4 * j + 1] + raw[4 * j + 2] + raw[4 * j + 3] - 510) * k) for j in range(n)])
