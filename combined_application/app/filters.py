"""Live audio filters for 16 kHz mono float audio. Feed any chunk size; the same number of samples comes back."""
import numpy as np
from scipy import signal

SR = 16000
NAMES = {"off": "Off (raw microphone)", "band": "Speech band only (cuts rumble and hiss)",
         "denoise": "Noise reduction"}


class Band:
    """100 Hz high-pass and 7 kHz low-pass. No noticeable delay."""

    def __init__(self):
        self.sos = np.vstack([signal.butter(2, 100, "highpass", fs=SR, output="sos"),
                              signal.butter(4, 7000, "lowpass", fs=SR, output="sos")])
        self.z = np.zeros((len(self.sos), 2))

    def process(self, x):
        y, self.z = signal.sosfilt(self.sos, x, zi=self.z)
        return y.astype(np.float32)


class Denoise:
    """Speech band, then a gain per frequency from a running estimate of the steady background (32 ms delay)."""
    N, HOP, FLOOR = 512, 256, 0.12

    def __init__(self):
        self.band = Band()
        self.win = np.sqrt(signal.windows.hann(self.N, sym=False)).astype(np.float32)
        k = self.N // 2 + 1
        self.inp, self.out = np.zeros(0, np.float32), np.zeros(self.N, np.float32)
        self.frame, self.tail = np.zeros(self.N, np.float32), np.zeros(self.HOP, np.float32)
        self.smooth, self.mins, self.cur, self.n = None, np.full((8, k), np.inf), np.full(k, np.inf), 0
        self.prev = np.zeros(k)

    def _frame(self, new):
        self.frame = np.concatenate([self.frame[self.HOP:], new])
        X = np.fft.rfft(self.frame * self.win)
        P = np.abs(X) ** 2 + 1e-14
        self.smooth = P if self.smooth is None else 0.8 * self.smooth + 0.2 * P
        self.cur = np.minimum(self.cur, self.smooth)
        self.n += 1
        if self.n % 12 == 0:                                    # minimum over the last ~1.5 s = the background
            self.mins = np.roll(self.mins, 1, axis=0)
            self.mins[0], self.cur = self.cur, np.full_like(self.cur, np.inf)
        noise = 1.8 * np.minimum(self.mins.min(axis=0), self.cur)
        post = P / noise
        prio = 0.96 * self.prev + 0.04 * np.maximum(post - 1, 0)
        g = np.maximum(prio / (1 + prio), self.FLOOR)
        self.prev = g * g * post
        y = np.fft.irfft(X * g) * self.win
        o = y[:self.HOP] + self.tail
        self.tail = y[self.HOP:]
        return o.astype(np.float32)

    def process(self, x):
        self.inp = np.concatenate([self.inp, self.band.process(x)])
        done = [self.out]
        while len(self.inp) >= self.HOP:
            done.append(self._frame(self.inp[:self.HOP]))
            self.inp = self.inp[self.HOP:]
        o = np.concatenate(done)
        self.out = o[len(x):]
        return o[:len(x)]


class Off:
    def process(self, x):
        return x


def live_filter(name):
    return {"off": Off, "band": Band, "denoise": Denoise}[name]()
