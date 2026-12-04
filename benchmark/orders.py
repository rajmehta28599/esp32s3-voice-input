"""The 15 spoken test orders, the computer voices that say them, and the background noise."""
import io
import os
import sys
import wave
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "combined_application" / "app"))

SR = 16000
VOICE_DIR = Path(os.environ.get("PIPER_VOICE_DIR", Path.home() / "piper_voices"))
CUSTOMER, OTHERS = "en_US-ljspeech-medium", "en_US-amy-medium"

# what is said, and the order it must become: (item, quantity, choice). None = not said, so the system must ask.
ORDERS = [
    ("two roti with butter", [("roti", 2, "butter")]),
    ("one naan with garlic", [("naan", 1, "garlic")]),
    ("three roti", [("roti", 3, None)]),
    ("dal tadka please", [("dal tadka", 1, None)]),
    ("one chai with sugar", [("chai", 1, "sugar")]),
    ("two chai no sugar", [("chai", 2, "no sugar")]),
    ("one paneer butter masala mild", [("paneer butter masala", 1, "mild")]),
    ("two lassi sweet", [("lassi", 2, "sweet")]),
    ("one roti with oil and one naan with butter", [("roti", 1, "oil"), ("naan", 1, "butter")]),
    ("four roti with oil", [("roti", 4, "oil")]),
    ("one dal tadka and two chai", [("dal tadka", 1, None), ("chai", 2, None)]),
    ("one naan plain", [("naan", 1, "plain")]),
    ("two roti with butter and one lassi salty", [("roti", 2, "butter"), ("lassi", 1, "salty")]),
    ("five chai with sugar", [("chai", 5, "sugar")]),
    ("one paneer masala spicy", [("paneer butter masala", 1, "spicy")]),
]


def is_exact(items, wanted):
    """Item, quantity and choice of every position are right."""
    return sorted(((i["item"], i["qty"], i["variant"]) for i in items), key=str) == sorted(wanted, key=str)


_voices = {}


def synth(text, voice):
    """Says the text with a Piper voice -> 16 kHz mono float."""
    from piper import PiperVoice
    if voice not in _voices:
        _voices[voice] = PiperVoice.load(str(VOICE_DIR / f"{voice}.onnx"))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        _voices[voice].synthesize_wav(text, w)
    buf.seek(0)
    with wave.open(buf) as w:
        rate, x = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), "<i2") / 32768
    return resample_poly(x, SR, rate).astype(np.float32) if rate != SR else x.astype(np.float32)


def speech_rms(x):
    """Level of the spoken parts only."""
    n = int(SR * 0.03)
    frames = np.sqrt(np.mean(x[:len(x) // n * n].reshape(-1, n) ** 2, axis=1))
    return float(np.sqrt(np.mean(frames[frames > max(0.01, 0.15 * frames.max())] ** 2)))


def kitchen_noise(n, rng):
    """Extractor hum and hiss (pink noise) with random clatter of pans and plates."""
    spec, f = np.fft.rfft(rng.standard_normal(n)), np.fft.rfftfreq(n, 1 / SR)
    f[0] = 1
    pink = np.fft.irfft(spec / np.sqrt(f), n)
    clatter = np.zeros(n)
    for _ in range(int(3 * n / SR)):
        k = int(SR * rng.uniform(0.01, 0.05))
        pos = rng.integers(0, max(1, n - k))
        clatter[pos:pos + k] += rng.standard_normal(k) * np.exp(-np.linspace(0, 6, k)) * rng.uniform(0.5, 1.5)
    return (0.8 * pink / pink.std() + 0.6 * clatter).astype(np.float32)


def voices_noise(n, rng, clips):
    """Other people ordering, without a pause."""
    parts, have = [], 0
    while have < n:
        parts.append(clips[rng.integers(len(clips))])
        have += len(parts[-1])
    return np.concatenate(parts)[:n]
