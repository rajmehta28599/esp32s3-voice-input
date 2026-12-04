#!/usr/bin/env python3
"""
Checks that a microphone really hears sound, and saves what it recorded.

  python mic_test.py                       test the only microphone connected
  python mic_test.py --list                show the microphones that are connected
  python mic_test.py --mic INMP441         choose one by name
  python mic_test.py --quick 10            no questions: record 10 seconds and report

The normal test has two parts: 5 quiet seconds, then 5 seconds of speech or clapping near the microphone. A wiring
fault shows up in the first part. A microphone that is powered but deaf only shows up in the second.

It works with the individual test firmware and with the combined firmware. Needs: pip install pyserial numpy
"""
import argparse
import datetime
import queue
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "combined_application" / "app"))
import board_link  # noqa: E402

SR = 16000
HEARS_DB = 10.0                                             # speech must be this much louder than the quiet room


def record(mic, seconds):
    """-> float samples, frames lost"""
    q, stats, stop = queue.Queue(), {"frames": 0, "lost": 0}, threading.Event()
    th = threading.Thread(target=board_link.source_for(mic), args=(mic["addr"], q, stats, stop, mic["index"]), daemon=True)
    th.start()
    parts, got, t0 = [], 0, time.time()
    while got < seconds * SR + SR // 2 and th.is_alive() and time.time() - t0 < seconds + 10:
        try:
            parts.append(q.get(timeout=0.5))
            got += len(parts[-1])
        except queue.Empty:
            pass
    stop.set()
    th.join(3)
    x = np.concatenate(parts) if parts else np.zeros(0, np.float32)
    return x[SR // 2:], stats["lost"]                       # the first half second is the stream starting


def dbfs(x):
    return 20 * np.log10(np.std(x) + 1e-9)


def loudest(x):
    """Level of the loudest quarter second, so a few claps count."""
    n = SR // 4
    return max(dbfs(x[i:i + n]) for i in range(0, max(1, len(x) - n + 1), n // 2))


def fault(x, seconds):
    """-> why this cannot be a working microphone, or None"""
    if len(x) < 0.9 * seconds * SR:
        return f"only {len(x) / SR:.1f} of {seconds} seconds arrived: check the USB cable"
    if x.max() - x.min() < 16 / 32768:
        return "flat line: the data wire is stuck, open or shorted, or the microphone has no power or clock"
    if np.mean(np.abs(x) > 0.976) > 0.3 or abs(x.mean()) > 0.73:
        return "stuck near full scale: the data wire is held high or low"
    return None


def report(title, x, lost):
    print(f"  {title:8} level {dbfs(x):6.1f} dBFS   loudest {loudest(x):6.1f} dBFS   peak {np.abs(x).max() * 100:5.1f} %   "
          f"DC {x.mean() * 32768:6.0f}   lost frames {lost}")


def save(folder, mic, x):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{mic['name']}_{datetime.datetime.now():%Y-%m-%d_%H-%M-%S}.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    print("  saved   ", path)


def test(mic, args):
    """-> True if the microphone passed"""
    print(f"\n{mic['label']}")
    steps = [("sound", args.quick, "")] if args.quick else [("quiet", 5, "Please be quiet. Press Enter to record the empty room."),
                                                          ("speech", 5, "Now press Enter, then speak or clap near the microphone for 5 seconds.")]
    result = {}
    for title, seconds, ask in steps:
        if ask:
            input("  " + ask)
        x, lost = record(mic, seconds)
        if len(x):
            report(title, x, lost)
            save(args.out, mic, x)
        why = fault(x, seconds)
        if why:
            print("  FAIL    ", why)
            return False
        result[title] = x
    if args.quick:
        print("  OK       the signal looks like a working microphone (hearing was not tested)")
        return True
    rise = loudest(result["speech"]) - dbfs(result["quiet"])
    ok = rise >= HEARS_DB
    print(f"  {'PASS' if ok else 'FAIL'}     the sound was {rise:.0f} dB above the quiet room (needed: {HEARS_DB:.0f} dB)")
    if not ok:
        print("           Repeat it closer to the microphone. If it stays like this, check the select pin and that the sound hole is open.")
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--mic", help="microphone or board name, or a part of it")
    ap.add_argument("--port", action="append", default=[], help="also ask this serial port")
    ap.add_argument("--wifi", action="append", default=[], metavar="ADDRESS", help="also look for a board at this address")
    ap.add_argument("--quick", type=int, metavar="SECONDS")
    ap.add_argument("--out", type=Path, default=Path("recordings"))
    args = ap.parse_args()

    found = board_link.scan(args.port, args.wifi)
    ready = [m for m in found if m["ready"] and (not args.mic or args.mic.lower() in m["label"].lower())]
    if args.list or not ready:
        for m in found or [{"label": "No boards found. Plug in the board's USB cable."}]:
            print(m["label"])
        sys.exit(0 if args.list else "No matching microphone is ready.")
    sys.exit(0 if all([test(m, args) for m in ready]) else 1)


if __name__ == "__main__":
    main()
