#!/usr/bin/env python3
"""
Pretends to be a voice board on this PC, so the application can be tried without any hardware.

  python simulate_board.py order1.wav order2.wav     in one terminal
  python voice_input_ui.py --wifi localhost          in another

Each recording is played as if it were spoken into the microphone, with a pause after it, then again from the start.
"""
import argparse
import json
import select
import socket
import time

import numpy as np

from board_link import HEADER, MAGIC, TCP_PORT, VERSION

SR, N = 16000, 320


def describe(mics):
    names = ["SIMULATED"] if mics == 1 else [f"SIMULATED {i + 1}" for i in range(mics)]
    return "\n#BOARD " + json.dumps({"name": "simulated-board", "mics": [{"name": n, "ok": True} for n in names], "wifi": True}) + "\n"


def load(path):
    import soundfile as sf
    from scipy.signal import resample_poly
    x, rate = sf.read(path, dtype="float32", always_2d=True)
    return resample_poly(x.mean(axis=1), SR, rate)


def frame(seq, pcm, mic=1):
    return HEADER.pack(MAGIC, VERSION, mic, seq & 0xFFFF, SR, len(pcm)) + pcm.astype("<i2").tobytes()


def serve(files, port=TCP_PORT, pause=6.0, noise_db=-60.0, host="127.0.0.1", mics=1):
    rng = np.random.default_rng()
    gap = np.zeros(int(pause * SR))
    audio = np.concatenate([gap] + [p for f in files for p in (0.3 * load(f), gap)])
    audio = audio[:len(audio) // N * N].reshape(-1, N)
    srv = socket.create_server((host, port))
    print(f"Simulated board ready on {host}:{port}. Ctrl+C to stop.", flush=True)
    while True:
        c, _ = srv.accept()
        with c:
            try:
                seq, t0, send = 0, time.time(), [1]
                while True:
                    if select.select([c], [], [], 0)[0]:
                        cmd = c.recv(64)
                        if not cmd:
                            break
                        for b in cmd.decode("ascii", "ignore"):
                            if b == "?":
                                c.sendall(describe(mics).encode())
                            elif b == "A":
                                send = range(1, mics + 1)
                            elif b.isdigit() and 1 <= int(b) <= mics:
                                send = [int(b)]
                    for m in send:                          # the same sound, with different noise
                        x = audio[seq % len(audio)] + rng.normal(0, 10 ** (noise_db / 20), N)
                        c.sendall(frame(seq, np.clip(x, -1, 1) * 32767, m))
                    seq += 1
                    time.sleep(max(0, t0 + seq * N / SR - time.time()))
            except OSError:
                pass


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("wav", nargs="+")
    ap.add_argument("--port", type=int, default=TCP_PORT)
    ap.add_argument("--pause", type=float, default=6.0, help="seconds between the recordings")
    ap.add_argument("--noise", type=float, default=-60.0, metavar="DBFS", help="room noise level")
    ap.add_argument("--mics", type=int, default=1, choices=(1, 2, 3), help="microphones on the simulated board")
    a = ap.parse_args()
    try:
        serve(a.wav, a.port, a.pause, a.noise, mics=a.mics)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
