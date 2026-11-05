"""Controlled degradation profiles. Parameters are ranges; the exact values for one item are drawn from a SHA-256 based stream keyed by (seed, item id, profile), so they are
reproducible and independent of the order in which items are built."""

# image: rotate_deg = max absolute skew; blur = Gaussian radius; noise_sigma = additive grey noise (grey levels); jpeg = quality (None = lossless PNG);
# contrast = factor applied around mid-grey; downscale = resolution loss (resize down then back); shade = strength of a vertical illumination gradient
IMAGE_PROFILES = {
    "P0": {"label": "clean", "rotate_deg": 0.0, "blur": 0.0, "noise_sigma": 0.0, "jpeg": None, "contrast": 1.0, "downscale": 1.0, "shade": 0.0},
    "P1": {"label": "mild scan", "rotate_deg": 1.0, "blur": 0.5, "noise_sigma": 5.0, "jpeg": 75, "contrast": 0.95, "downscale": 1.0, "shade": 0.0},
    "P2": {"label": "moderate scan", "rotate_deg": 3.0, "blur": 0.9, "noise_sigma": 12.0, "jpeg": 55, "contrast": 0.85, "downscale": 0.8, "shade": 0.10},
    "P3": {"label": "heavy scan", "rotate_deg": 5.0, "blur": 1.3, "noise_sigma": 22.0, "jpeg": 35, "contrast": 0.70, "downscale": 0.65, "shade": 0.20},
}

# audio: telephone = band-limit to 8 kHz telephone band; snr_db = additive white noise (None = none); echo = room echo gain (0 = none); clip = pre-clip gain (1 = none)
AUDIO_PROFILES = {
    "A0": {"label": "clean TTS", "telephone": False, "snr_db": None, "echo": 0.0, "clip": 1.0},
    "A1": {"label": "telephone + noise 20 dB", "telephone": True, "snr_db": 20.0, "echo": 0.0, "clip": 1.0},
    "A2": {"label": "noisy room: echo + noise 10 dB + clipping", "telephone": False, "snr_db": 10.0, "echo": 0.35, "clip": 2.5},
}

# fonts used for rendering (requested by file name; the manifest records the SHA-256 of the file actually used)
FONTS = ("arial.ttf", "cour.ttf", "times.ttf")
VOICES = ("Microsoft Zira Desktop", "Microsoft David Desktop")
VOICE_RATES = (0, -1, 1)

GAP_SECONDS = 1.0       # silence between dictated lines
LEAD_SECONDS = 0.5
TAIL_SECONDS = 0.5
