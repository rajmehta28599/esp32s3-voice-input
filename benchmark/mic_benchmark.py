#!/usr/bin/env python3
"""
Compares the connected microphones with real sound: a loudspeaker plays the same test recording for every microphone,
and the application's own listener and recogniser are scored on it.

  python benchmark/mic_benchmark.py record     make the test recording, play it and record every microphone twice
  python benchmark/mic_benchmark.py analyse    score the recordings, print the tables, write results/mic_benchmark.json

Put the boards in front of the loudspeaker and do not move anything until the recording has finished. The sound goes to
the default output of this PC (Linux: pw-play, paplay or aplay). One pass takes about 2.5 minutes per microphone.
The recordings also contain whatever is said in the room, so they stay in benchmark/recordings, which git ignores.
"""
import json
import queue
import sys
import threading
import time
from pathlib import Path

import numpy as np
from scipy import signal

from orders import ORDERS, OTHERS, SR, is_exact, kitchen_noise, speech_rms, synth
import board_link
from assistant import Assistant
from audio_out import play_file, write_wav
from filters import NAMES, live_filter
from listener import Listener
from nlu import parse_order

HERE = Path(__file__).resolve().parent
REC = HERE / "recordings"
PLAY_RATE, KITCHEN_SNR, RUNS = 48000, 8, 2
VOICE = OTHERS
CONDITIONS = ("quiet", "kitchen")
BANDS = (250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300)


def db(x):
    return float(20 * np.log10(np.sqrt(np.mean(np.square(x))) + 1e-9))


def sweep(rate):
    t = np.arange(4 * rate) / rate
    return signal.chirp(t, 200, 4, 7000, method="log") * signal.windows.tukey(len(t), 0.04)


# ---------------------------------------------------------------- record
def make_playlist():
    """7 s silence, a 4 s sweep, the 15 orders, then the 15 orders with kitchen noise. -> times of everything"""
    clips = [synth(text, VOICE) for text, _ in ORDERS]
    level = np.mean([speech_rms(c) for c in clips])
    clips = [c * level / speech_rms(c) for c in clips]
    parts, times, pos = [], {}, 0

    def add(x):
        nonlocal pos
        parts.append(np.asarray(x, np.float32))
        pos += len(x)

    def hush(seconds):
        add(np.zeros(int(seconds * SR)))
    hush(7)
    times["sweep"] = pos / SR
    hush(4 + 1.5)
    for name in CONDITIONS:
        start, marks = pos, []
        if name == "kitchen":
            hush(5)                                         # noise alone first, so the listener can measure it
        for c in clips:
            marks.append([pos / SR, (pos + len(c)) / SR])
            add(c)
            hush(2)
        if name == "quiet":
            hush(1)
        times[name] = {"start": start / SR, "end": pos / SR, "orders": marks}
    x = np.concatenate(parts)
    a, b = (int(round(times["kitchen"][k] * SR)) for k in ("start", "end"))
    noise = kitchen_noise(b - a, np.random.default_rng(42))
    x[a:b] += noise * level / noise.std() / 10 ** (KITCHEN_SNR / 20)
    x = np.concatenate([0.85 * x / np.abs(x).max(), np.zeros(int(1.5 * SR), np.float32)])
    y, i = signal.resample_poly(x, PLAY_RATE, SR), int(times["sweep"] * PLAY_RATE)
    y[i:i + 4 * PLAY_RATE] += 0.5 * sweep(PLAY_RATE)
    times["length"] = len(x) / SR
    REC.mkdir(exist_ok=True)
    write_wav(REC / "playlist.wav", y, PLAY_RATE)
    (REC / "playlist.json").write_text(json.dumps(times))
    return times


def record_one(mic, name):
    q, stats, stop = queue.Queue(), {"frames": 0, "lost": 0}, threading.Event()
    th = threading.Thread(target=board_link.source_for(mic), args=(mic["addr"], q, stats, stop, mic["index"]), daemon=True)
    th.start()
    time.sleep(1.5)
    while not q.empty():
        q.get()
    stats.update(frames=0, lost=0)
    t0 = time.time()
    play_file(REC / "playlist.wav")
    time.sleep(0.5)
    parts = []
    while not q.empty():
        parts.append(q.get())
    seconds = time.time() - t0
    stop.set()
    th.join(3)
    x = np.concatenate(parts) if parts else np.zeros(0, np.float32)
    write_wav(REC / f"{name}.wav", x)
    info = {"mic": mic["name"], "frames": len(x) // 320, "lost": stats["lost"], "samples_per_second": round(len(x) / seconds, 1)}
    (REC / f"{name}.json").write_text(json.dumps(info))
    print(f"{name}: {len(x) / SR:.1f} s recorded, {stats['lost']} frames lost", flush=True)


def record():
    mics = [m for m in board_link.scan(sys.argv[2:]) if m["ready"]]
    if not mics:
        sys.exit("No microphone is ready. Run board_link.py to see why.")
    length = make_playlist()["length"]
    print(f"{len(mics)} microphones, {RUNS} passes of {length:.0f} s each. Please keep the room as it is.", flush=True)
    for run in range(RUNS):
        for m in mics if run % 2 == 0 else mics[::-1]:      # the opposite order the second time
            record_one(m, f"{m['name']}_run{run + 1}")


# ---------------------------------------------------------------- analyse
def analyse_one(path, times, assistant):
    import soundfile as sf
    x, _ = sf.read(path, dtype="float32")
    r = json.loads(path.with_suffix(".json").read_text())
    r["clipped"], r["dc"] = int((np.abs(x) > 0.999).sum()), round(float(x[:5 * SR].mean() * 32768), 1)
    x = x - x.mean()
    if np.ptp(x) < 16 / 32768:
        r["fault"] = "no signal"
        return r

    # the sweep tells where the test recording starts in this file
    sw = sweep(SR)
    c = np.abs(signal.hilbert(signal.fftconvolve(x[:20 * SR], sw[::-1], "valid")))
    offset = int(c.argmax()) / SR - times["sweep"]

    def cut(a, b):
        return x[int(max(0, a + offset) * SR):int((b + offset) * SR)]
    room, s = cut(1.0, 6.3), cut(times["sweep"], times["sweep"] + 4)
    r["room_db"] = round(db(room), 1)
    r["sweep_db"] = round(float(20 * np.log10(c.max() / (sw @ sw) / np.sqrt(2) + 1e-9)), 1)

    # third-octave response, loudspeaker and room included: only useful to compare microphones
    f, H2 = np.fft.rfftfreq(len(s), 1 / SR), np.abs(np.fft.rfft(s)) ** 2
    H0, N2 = np.abs(np.fft.rfft(sw, len(s))) ** 2, np.abs(np.fft.rfft(np.resize(room, len(s)))) ** 2
    r["response_db"] = {}
    for fc in BANDS:
        m = (f > fc / 2 ** (1 / 6)) & (f < fc * 2 ** (1 / 6))
        r["response_db"][fc] = round(float(10 * np.log10(max(H2[m].sum() - N2[m].sum(), 1e-12) / H0[m].sum())), 1)

    for name in CONDITIONS:
        t = times[name]
        speech = np.mean(np.concatenate([cut(a + 0.1, b - 0.1) for a, b in t["orders"]]) ** 2)
        gaps = np.mean(np.concatenate([cut(b + 0.5, b + 1.7) for a, b in t["orders"]]) ** 2)
        r[name] = {"speech_above_noise_db": round(float(10 * np.log10(max(speech - gaps, 1e-12) / gaps)), 1), "filters": {}}
        lead = room if name == "quiet" else np.zeros(0, np.float32)
        live = np.concatenate([lead, cut(t["start"], t["end"])]).astype(np.float32)
        live = live[:len(live) // 320 * 320]
        spans = [((a - t["start"]) * SR + len(lead), (b - t["start"]) * SR + len(lead)) for a, b in t["orders"]]
        ear, found = Listener(), []
        for i in range(0, len(live), 320):
            if ear.feed(live[i:i + 320]) is not None:
                found.append(ear.span)
        for flt in NAMES:
            y, heard, asked, false = live_filter(flt).process(live), {}, set(), 0
            for a, b in found:
                hit = [k for k, (s0, s1) in enumerate(spans) if a < s1 and b > s0]
                if not hit:
                    false += 1
                    continue
                text, _, sure, _ = assistant.hear(y[a:b])
                heard.setdefault(hit[-1], []).append(text)
                if not sure:
                    asked.add(hit[-1])
            exact = sum(is_exact(parse_order(" , ".join(v), assistant.menu)[0], ORDERS[k][1]) for k, v in heard.items())
            r[name]["filters"][flt] = {"exact": exact, "wrong": len(heard) - exact, "missed": len(spans) - len(heard),
                                       "asked_first": len(asked), "false": false}
    return r


def table(head, rows):
    print("\n| " + " | ".join(head) + " |\n|" + "---|" * len(head))
    for row in rows:
        print("| " + " | ".join(str(c) for c in row) + " |")


def analyse():
    times, results = json.loads((REC / "playlist.json").read_text()), {}
    assistant = Assistant("offline", mute=True)
    for f in sorted(REC.glob("*_run?.wav")):
        print("scoring", f.name, flush=True)
        results[f.stem] = analyse_one(f, times, assistant)
    good, mics = {}, {}
    for r in results.values():
        mics.setdefault(r["mic"], []).append(r)
        if "fault" not in r:
            good.setdefault(r["mic"], []).append(r)
    n = len(ORDERS)

    def total(m, cond, flt, key):
        return sum(r[cond]["filters"][flt][key] for r in good[m])

    def mean(m, get):
        return sum(map(get, good[m])) / len(good[m])
    table(["Microphone", "Condition", "Exact", "Wrong", "Missed", "Asked first", "False", "Speech above noise"],
          [[m, c, f"{total(m, c, 'off', 'exact')}/{n * len(good[m])}", *(total(m, c, "off", k) for k in ("wrong", "missed", "asked_first", "false")),
            f"{mean(m, lambda r: r[c]['speech_above_noise_db']):.1f} dB"] for m in good for c in CONDITIONS])
    table(["Filter (exact orders)"] + [f"{m}, {c}" for m in good for c in CONDITIONS],
          [[NAMES[f]] + [f"{total(m, c, f, 'exact')}/{n * len(good[m])}" for m in good for c in CONDITIONS] for f in NAMES])
    table(["Microphone", "Samples per second", "Frames", "Lost", "Room noise", "Test sweep"],
          [[m, f"{mean(m, lambda r: r['samples_per_second']):.0f}", sum(r["frames"] for r in good[m]), sum(r["lost"] for r in good[m]),
            f"{mean(m, lambda r: r['room_db']):.1f} dBFS", f"{mean(m, lambda r: r['sweep_db']):.1f} dBFS"] for m in good])
    for m in mics:
        if m not in good:
            print(f"\n{m}: no signal in any recording, not scored.")
    out = HERE / "results" / "mic_benchmark.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(results, indent=1) + "\n")


if __name__ == "__main__":
    {"record": record, "analyse": analyse}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: print(__doc__))()
