#!/usr/bin/env python3
"""
Always-on listening test without any hardware: 15 spoken orders inside one unbroken noisy stream go through the same
listener and recogniser as the application.

  python benchmark/noise_test.py          prints the table and writes benchmark/results/noise_test.json

exact    item, quantity and choice are all right        wrong    a sentence was caught but the order is not right
missed   no sentence was caught                         false    something was caught although nobody was ordering
"""
import json
import sys
from pathlib import Path

import numpy as np

from orders import CUSTOMER, ORDERS, OTHERS, SR, is_exact, kitchen_noise, speech_rms, synth, voices_noise
from assistant import Assistant, normalise
from listener import Listener
from nlu import parse_order

CONDITIONS = [("none", 60), ("kitchen", 10), ("kitchen", 5), ("other voices", 20), ("other voices", 10), ("other voices", 5)]
PAUSE, LEAD = 5, 8                                          # seconds between the orders, and before the first


def stream(kind, snr, clips, others):
    """-> audio, [(first, last sample)] of every order"""
    parts, spans, pos = [np.zeros(LEAD * SR, np.float32)], [], LEAD * SR
    for c in clips:
        spans.append((pos, pos + len(c)))
        parts += [c, np.zeros(PAUSE * SR, np.float32)]
        pos += len(c) + PAUSE * SR
    x, rng = np.concatenate(parts), np.random.default_rng(5)
    noise = voices_noise(len(x), rng, others) if kind == "other voices" else kitchen_noise(len(x), rng)
    level = np.mean([speech_rms(c) for c in clips])
    x = x + noise * level / np.sqrt(np.mean(noise ** 2)) / 10 ** (snr / 20)
    return (0.3 * x / np.abs(x).max()).astype(np.float32), spans


def score(x, spans, offline, menu):
    ear, heard, false, wait = Listener(), {}, 0, []
    for i in range(0, len(x), 320):
        sentence = ear.feed(x[i:i + 320])
        if sentence is None:
            continue
        a, b = ear.span
        hit = [k for k, (s, e) in enumerate(spans) if a < e and b > s]
        if not hit:
            false += 1
            continue
        wait.append((i + 320 - spans[hit[-1]][1]) / SR)
        heard.setdefault(hit[-1], []).append(offline.recognise(normalise(sentence)))
    exact = sum(is_exact(parse_order(" , ".join(t), menu)[0], ORDERS[k][1]) for k, t in heard.items())
    return {"exact": exact, "wrong": len(heard) - exact, "missed": len(spans) - len(heard), "false": false,
            "reply_after_s": round(float(np.mean(wait)), 2) if wait else None}


def main():
    model = sys.argv[1] if len(sys.argv) > 1 else "medium"
    a = Assistant("offline", model)
    clips, others = [synth(t, CUSTOMER) for t, _ in ORDERS], [synth(t, OTHERS) for t, _ in ORDERS]
    rows = []
    print(f"Whisper {model}, {len(ORDERS)} orders\n{'noise':14}{'speech/noise':>13}  exact  wrong  missed  false  sentence complete after")
    for kind, snr in CONDITIONS:
        r = score(*stream(kind, snr, clips, others), a.offline, a.menu)
        rows.append({"noise": kind, "snr_db": None if kind == "none" else snr, **r})
        print(f"{kind:14}{'clean' if kind == 'none' else f'{snr} dB':>13}  {r['exact']:>5}  {r['wrong']:>5}  {r['missed']:>6}  {r['false']:>5}  {r['reply_after_s']} s", flush=True)
    out = Path(__file__).parent / "results" / "noise_test.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"model": model, "orders": len(ORDERS), "customer": CUSTOMER, "others": OTHERS, "rows": rows}, indent=1) + "\n")


if __name__ == "__main__":
    main()
