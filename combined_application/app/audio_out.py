"""Sound output on this PC: the live microphone, replies and short clips."""
import collections
import os
import shutil
import subprocess
import threading
import wave

import numpy as np

SR = 16000


def write_wav(path, x, rate=SR):
    """x: float samples, -1..1"""
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def play_file(path):
    """Plays a WAV file and returns when it has finished."""
    if os.name == "nt":
        import winsound
        winsound.PlaySound(str(path), winsound.SND_FILENAME)
        return
    player = next((p for p in ("pw-play", "paplay", "aplay") if shutil.which(p)), None)
    if player:
        subprocess.run([player, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)


class MicPlayer:
    """Plays what the microphone hears, live. It runs in its own thread and drops old audio instead of falling behind,
    so it can never slow down the ordering. It switches itself off if a loudspeaker starts to squeal."""

    def __init__(self, gain=12.0, on_squeal=None):
        self.gain, self.on, self.on_squeal = gain, True, on_squeal
        self.queue, self.ok, self.loud, self.proc = collections.deque(maxlen=12), True, 0, None     # at most 240 ms late
        self.wake = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def feed(self, x):
        if self.on and self.ok:
            self.queue.append(x)
            self.wake.set()

    def close(self):
        self.ok = False
        self.wake.set()

    def _open(self):
        if os.name == "nt":
            try:
                import sounddevice as sd
            except ImportError:
                print("To hear the microphone on Windows: pip install sounddevice", flush=True)
                return None
            st = sd.RawOutputStream(samplerate=SR, channels=1, dtype="int16", latency="low")
            st.start()
            return st.write
        cmd = (["pacat", "--playback", "--raw", "--rate=16000", "--channels=1", "--format=s16le", "--latency-msec=80"]
               if shutil.which("pacat") else
               ["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", "16000", "-c", "1", "-B", "120000"])
        if not shutil.which(cmd[0]):
            print("No audio player found (pacat or aplay), so the microphone cannot be played.", flush=True)
            return None
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, bufsize=0)
        return self.proc.stdin.write

    def _run(self):
        write = self._open()
        while write and self.ok:
            self.wake.wait()
            self.wake.clear()
            while self.queue and self.ok:
                y = np.tanh(self.queue.popleft() * self.gain)       # soft limit: loud sounds do not crackle
                self.loud = self.loud + 1 if np.sqrt(np.mean(y ** 2)) > 0.6 else 0
                if self.loud > 50:                                  # a full second at the limit: feedback, not speech
                    self.on, self.loud = False, 0
                    self.queue.clear()
                    if self.on_squeal:
                        self.on_squeal()
                    else:
                        print("Live sound switched off: the loudspeaker was squealing. Use headphones.", flush=True)
                    continue
                try:
                    write((y * 30000).astype("<i2").tobytes())
                except Exception as e:
                    print("Live sound stopped:", e, flush=True)
                    write = None
                    break
        self.ok = False
        if self.proc:
            self.proc.kill()
