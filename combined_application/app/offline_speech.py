"""Offline English speech: Whisper for recognition (GPU if there is one) and Piper for the spoken replies.

The voice is downloaded once:
  python -m piper.download_voices --download-dir ~/piper_voices en_US-ljspeech-medium
"""
import ctypes
import glob
import os
import wave
from pathlib import Path

import numpy as np

SR = 16000
VOICE_DIR = Path(os.environ.get("PIPER_VOICE_DIR", Path.home() / "piper_voices"))
VOICE = "en_US-ljspeech-medium"


def _gpu_ready():
    """Loads the CUDA libraries that pip installed (nvidia-cublas-cu12, nvidia-cudnn-cu12), so no system-wide CUDA is needed."""
    import ctranslate2
    try:
        import nvidia
        for d in nvidia.__path__:
            for pattern in ("cublas/lib/libcublasLt.so.*", "cublas/lib/libcublas.so.*", "cudnn/lib/libcudnn.so.*"):
                for f in glob.glob(f"{d}/{pattern}"):
                    ctypes.CDLL(f, mode=ctypes.RTLD_GLOBAL)
    except (ImportError, OSError):
        return False
    return ctranslate2.get_cuda_device_count() > 0


class OfflineSpeech:
    def __init__(self, menu, model="medium"):
        from faster_whisper import WhisperModel
        gpu = _gpu_ready()
        self.model = WhisperModel(model, device="cuda" if gpu else "cpu", compute_type="int8_float16" if gpu else "int8", cpu_threads=8)
        words = [a for it in menu["items"].values() for a in it["aliases"] if a.isascii()][:30]
        words += [a for it in menu["items"].values() for v in it["variants"].values() for a in v if a.isascii()][:30]
        self.hint = "Restaurant order: " + ", ".join(dict.fromkeys(words))
        self.voice = None
        self.recognise(np.zeros(SR, np.float32))                    # the first call is slow, so make it now

    def recognise(self, x, hints=True):
        """hints=True helps with words such as "roti" and "chai", but also bends other words towards the menu."""
        segments, _ = self.model.transcribe(x, language="en", beam_size=5, initial_prompt=self.hint if hints else None,
                                            condition_on_previous_text=False, max_new_tokens=60 if hints else 100)
        return " ".join(s.text.strip() for s in segments).strip()

    def say(self, text, path):
        """Writes the spoken text to a WAV file."""
        if self.voice is None:
            from piper import PiperVoice
            f = VOICE_DIR / f"{VOICE}.onnx"
            if not f.exists():
                raise FileNotFoundError(f"The reply voice is missing. Run: python -m piper.download_voices --download-dir {VOICE_DIR} {VOICE}")
            self.voice = PiperVoice.load(str(f))
        with wave.open(str(path), "wb") as w:
            self.voice.synthesize_wav(text, w)
