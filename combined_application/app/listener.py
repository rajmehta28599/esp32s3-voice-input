"""Cuts an endless live audio stream into sentences, for always-on listening in a noisy room."""
import collections

import numpy as np

SR = 16000


class Listener:
    """feed() audio in any chunk size; it returns one sentence when a customer has finished speaking, else None.

    1. Silero voice detector (part of faster-whisper): is this speech at all?
    2. Foreground test: the voice must stand out from the recent room level, so people talking further away are
       not taken as the customer and do not keep a sentence open forever.
    The first CALIB seconds only measure the room.
    """
    END_SILENCE, PAD, LONGEST, CALIB = 0.7, 0.25, 12.0, 3.0         # seconds
    START_DB, KEEP_DB, RANGE_DB = 7.0, 3.0, 10.0
    HOP = 320                                                       # 20 ms

    def __init__(self):
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        self.vad = get_speech_timestamps
        self.opt = VadOptions(min_speech_duration_ms=200, min_silence_duration_ms=200, speech_pad_ms=60)
        self.room = collections.deque(maxlen=1500)                  # level of the last 30 s that was not the customer
        self.buf, self.new, self.seen = np.zeros(0, np.float32), 0, 0
        self.span = (0, 0)                                          # last sentence: first and last sample since the start
        self.margin = 0.0                                           # and how far it stood out from the room, dB

    def _levels(self, x):
        e = np.mean(x[:len(x) // self.HOP * self.HOP].reshape(-1, self.HOP) ** 2, axis=1)
        e = np.convolve(np.pad(e, 7, mode="edge"), np.ones(15) / 15, mode="valid")      # 300 ms average
        return 10 * np.log10(e + 1e-10)

    def _drop(self, keep):
        """Forgets all but the last `keep` samples; what is forgotten describes the room."""
        n = max(0, (len(self.buf) - keep) // self.HOP)
        if n:
            self.room.extend(self._levels(self.buf)[:n])
            self.buf = self.buf[n * self.HOP:]

    def feed(self, x):
        self.buf = np.concatenate([self.buf, x])
        self.new += len(x)
        self.seen += len(x)
        if self.new < SR // 5:                                      # look five times per second
            return None
        self.new = 0
        if self.seen < self.CALIB * SR or not self.room:
            self._drop(SR // 2)
            return None
        level = self._levels(self.buf)
        gain = min(30.0, 0.5 / (np.abs(self.buf).max() + 1e-6))     # the detector expects normal speech level
        speech = np.zeros(len(level), bool)
        for t in self.vad(self.buf * gain, self.opt):
            speech[t["start"] // self.HOP:t["end"] // self.HOP + 1] = True
        room = np.percentile(self.room, 70)
        if not speech.any() or level[speech].max() < room + self.START_DB:
            self._drop(int(1.5 * SR))
            return None
        on = np.flatnonzero(speech & (level > max(level[speech].max() - self.RANGE_DB, room + self.KEEP_DB)))
        quiet = len(self.buf) - (on[-1] + 1) * self.HOP
        if quiet < self.END_SILENCE * SR and len(self.buf) < self.LONGEST * SR:
            return None
        a = max(0, int(on[0] * self.HOP - self.PAD * SR))
        b = min(len(self.buf), int((on[-1] + 1) * self.HOP + self.PAD * SR))
        base = self.seen - len(self.buf)
        self.span, self.margin = (base + a, base + b), float(level[speech].max() - room)
        sentence, self.buf = self.buf[a:b], np.zeros(0, np.float32)
        return sentence if len(on) * self.HOP >= 0.25 * SR else None

    def above_room(self, x):
        """How far this sound stands out from the room, dB."""
        return float(self._levels(x).max() - np.percentile(self.room, 70)) if self.room and len(x) >= self.HOP else 0.0

    def reset(self, keep=0):
        """Forgets the sound so far, except the last `keep` samples."""
        self.buf, self.new = self.buf[max(0, len(self.buf) - keep):], 0


class Group:
    """Several microphones that hear the same customer, with one Listener each. They may be on different boards.

    When the first microphone has heard a sentence, the others get a moment to finish theirs. Then the same stretch of
    time is cut out of every microphone, so one spoken sentence gives one result and not one per microphone.
    """
    WAIT, KEEP = 0.4, 30                                            # seconds

    def __init__(self, n):
        self.ears = [Listener() for _ in range(n)]
        self.sound = [collections.deque(maxlen=self.KEEP * SR // Listener.HOP) for _ in range(n)]
        self.hits, self.mark = {}, []

    def ready(self):
        """The room has been measured by every microphone that delivers sound."""
        seen = [e.seen for e in self.ears if e.seen]
        return bool(seen) and min(seen) > Listener.CALIB * SR

    def feed(self, i, x, y=None):
        """x: sound of microphone i, y: the same sound after a filter. Returns None, or for every microphone
        {"raw", "x": sound before and after the filter, "db": above the room, "ok": loud enough to be recognised}"""
        ear = self.ears[i]
        self.sound[i].append((x, x if y is None else y))
        if ear.feed(x) is not None and i not in self.hits:
            if not self.hits:
                self.mark = [e.seen for e in self.ears]
            self.hits[i] = ear.margin, ear.span
        if not self.hits or (len(self.hits) < len(self.ears)
                             and max(e.seen - m for e, m in zip(self.ears, self.mark)) < self.WAIT * SR):
            return None
        # All positions are counted back from now, because the boards did not start at the same moment.
        best = max(self.hits, key=lambda k: self.hits[k][0])
        start = self.ears[best].seen - self.hits[best][1][0]
        end = max(0, min(self.ears[k].seen - span[1] for k, (_, span) in self.hits.items()))
        out = []
        for k, e in enumerate(self.ears):
            alive = k in self.hits or e.seen > self.mark[k]         # else the board was unplugged and its sound is old
            if alive and self.sound[k]:
                raw, filtered = (np.concatenate(c) for c in zip(*self.sound[k]))
                a, b = max(0, len(raw) - start), max(0, len(raw) - end)
                raw, filtered = raw[a:b], filtered[a:b]
            else:
                raw = filtered = np.zeros(0, np.float32)
            db = self.hits[k][0] if k in self.hits else e.above_room(raw)
            out.append({"raw": raw, "x": filtered, "db": round(db, 1),
                        "ok": len(raw) >= 0.25 * SR and (k in self.hits or db >= Listener.START_DB)})
            e.reset(keep=end)
        self.hits = {}
        return out

    def reset(self):
        self.hits = {}
        for e in self.ears:
            e.reset()
