#!/usr/bin/env python3
"""
Voice input on the command line: listens all the time and turns speech into text.
With --listen it only writes the text. Without it, it runs the example application: it answers orders aloud and saves them.

  python voice_input.py --listen              speech to text, first microphone found (USB cable, then Wi-Fi)
  python voice_input.py                       the ordering example
  python voice_input.py --mic INMP441         choose a microphone by name
  python voice_input.py --mic all             all microphones of all boards at the same time
  python voice_input.py --wifi 192.168.1.50   look for the board at this address too
  python voice_input.py --wav order.wav       use recordings instead of a board
"""
import argparse
import queue
import sys
import threading
import time

import numpy as np

import board_link
from assistant import DATA, Assistant, choose_engine
from audio_out import MicPlayer, write_wav
from cloud import CloudError
from filters import NAMES, live_filter
from listener import SR, Group, Listener


def choose_mic(args):
    found = board_link.scan(args.port, args.wifi)
    ready = [m for m in found if m["ready"]]
    if args.mic == "all" and ready:
        return ready
    pick = [m for m in ready if not args.mic or args.mic.lower() in m["label"].lower()]
    if pick:
        return pick[:1]
    for m in found:
        print(" ", m["label"])
    sys.exit("No matching microphone is ready." if found else "No board found. Plug in its USB cable.")


def run_files(args, assistant):
    ear = Listener()
    import soundfile as sf
    from scipy.signal import resample_poly
    for f in args.wav:
        x, rate = sf.read(f, dtype="float32", always_2d=True)
        x = resample_poly(x.mean(axis=1), SR, rate).astype(np.float32) if rate != SR else x.mean(axis=1)
        hush = np.random.default_rng(0).normal(0, 1e-4, 4 * SR).astype(np.float32)
        x = np.concatenate([hush, x, hush[:int(1.5 * SR)]])
        for i in range(0, len(x), 320):
            sentence = ear.feed(x[i:i + 320])
            if sentence is not None:
                assistant.turn(live_filter(args.filter).process(sentence), mic=f, order=not args.listen)


def run_live(args, assistant):
    mics = choose_mic(args)
    q, stats, stop = queue.Queue(), {"frames": 0, "lost": 0}, threading.Event()
    sources = board_link.start_sources(mics, [board_link.Tagged(q, i) for i in range(len(mics))], stats, stop)
    player = MicPlayer(args.monitor) if args.monitor else None
    ears, recorded, ready, t0 = Group(len(mics)), [[] for _ in mics], False, time.time()

    def take(timeout=0):
        i, x = q.get(timeout=timeout) if timeout else q.get_nowait()
        if args.record:
            recorded[i].append(x)
        return i, x
    try:
        while any(t.is_alive() for t in sources) and (not args.seconds or time.time() - t0 < args.seconds):
            try:
                i, x = take(0.5)
            except queue.Empty:
                continue
            if not ready:
                ready = True
                print("Listening on " + " and ".join(m["label"] for m in mics) + ". Speak after 3 seconds. Ctrl+C to stop.", flush=True)
            if player and i == 0:
                player.feed(x)
            sentence = ears.feed(i, x)
            if sentence is not None:
                for t, m in zip(sentence, mics):
                    t.update(mic=m["name"], x=live_filter(args.filter).process(t["x"]))
                one = len(mics) == 1
                assistant.turn(sentence[0]["x"] if one else sentence, mic=mics[0]["name"], order=not args.listen)
                if not args.listen:
                    while not q.empty():                    # drop what the microphones heard of our own reply
                        take()
                    ears.reset()
    except KeyboardInterrupt:
        pass
    stop.set()
    for t in sources:
        t.join(3)
    for m, r in zip(mics, recorded):
        if r:
            write_wav(args.record if len(mics) == 1 else f"{args.record.removesuffix('.wav')}_{m['name']}.wav", np.concatenate(r))
    print(f"\nStopped. {stats['frames']} audio frames received, {stats['lost']} lost." + ("" if args.listen else f" Orders are saved in {DATA}"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mic", help="microphone or board name, or a part of it, or \"all\"")
    ap.add_argument("--port", action="append", default=[], help="also ask this serial port")
    ap.add_argument("--wifi", action="append", default=[], metavar="ADDRESS", help="also look for a board at this address")
    ap.add_argument("--wav", nargs="+", help="use recordings instead of a board")
    ap.add_argument("--listen", action="store_true", help="only write down what is heard, no replies")
    ap.add_argument("--engine", choices=("auto", "cloud", "offline"), default="auto",
                    help="auto: cloud when an API key is saved, otherwise offline")
    ap.add_argument("--model", default="medium", help="offline Whisper model (tiny, base, small, medium, ...)")
    ap.add_argument("--filter", choices=tuple(NAMES), default="off")
    ap.add_argument("--monitor", nargs="?", type=float, const=12.0, metavar="VOLUME",
                    help="also play the microphone live (use headphones: a loudspeaker will squeal)")
    ap.add_argument("--mute", action="store_true", help="do not play the spoken replies")
    ap.add_argument("--log", action="store_true", help="also keep the text of every sentence heard")
    ap.add_argument("--record", metavar="FILE.wav", help="save the live audio")
    ap.add_argument("--seconds", type=float, help="stop after this long")
    args = ap.parse_args()

    engine = choose_engine(args.engine)
    print("Speech engine:", engine + (" (English only; see cloud.py for Hindi and Gujarati)" if engine == "offline" else ""), flush=True)
    try:
        assistant = Assistant(engine, args.model, args.mute, args.log)
    except CloudError as e:
        sys.exit(str(e))
    (run_files if args.wav else run_live)(args, assistant)


if __name__ == "__main__":
    main()
