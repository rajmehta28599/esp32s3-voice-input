"""Finds microphone boards and receives their live audio over the USB cable or Wi-Fi.

Needs only pyserial and numpy. The format is described in docs/protocol.md.

  python board_link.py                      list the microphones that are connected
  python board_link.py --wifi 192.168.1.50  also look for a board at this address
"""
import argparse
import json
import re
import socket
import struct
import threading
import time

import numpy as np

BAUDS, TCP_PORT = (921600, 2000000), 8083                   # a board with three microphones needs the second speed
MAGIC, HEADER = b"MICF", struct.Struct("<4sBBHHH")          # magic, version, microphone, sequence, rate, samples
VERSION = 1
USB_IDS = {(0x1A86, 0x55D3)}                                # CH343, the serial chip on the Waveshare board
WIFI_NAMES = ["voice-board-1.local", "voice-board-2.local"]
DESCRIPTION = re.compile(rb"#BOARD (\{.*?\})\r?\n")


# ---------------------------------------------------------------- receiving
def parse_frames(buf, on_frame):
    """Takes complete frames out of buf (a bytearray) and calls on_frame(mic, seq, rate, int16 samples).
    Start-up text and damaged bytes are skipped; a half-received frame stays in buf."""
    while True:
        j = buf.find(MAGIC)
        if j < 0:
            del buf[:max(0, len(buf) - len(MAGIC) + 1)]
            return
        del buf[:j]
        if len(buf) < HEADER.size:
            return
        _, version, mic, seq, rate, n = HEADER.unpack_from(buf)
        if version != VERSION or not 1 <= n <= 4096:
            del buf[:1]                                     # these four bytes were not a header: search on
            continue
        end = HEADER.size + 2 * n
        if len(buf) < end:
            return
        pcm = np.frombuffer(bytes(buf[HEADER.size:end]), "<i2")
        del buf[:end]
        on_frame(mic, seq, rate, pcm)


class Receiver:
    """Turns received bytes into float samples in a queue and counts lost frames.
    out: a queue for microphone `mic`, or {microphone number: queue} for several at the same time."""

    def __init__(self, out, stats, mic=1):
        self.out, self.stats, self.buf, self.last = out if isinstance(out, dict) else {mic: out}, stats, bytearray(), {}
        self.command = b"A" if len(self.out) > 1 else b"%d" % next(iter(self.out))     # what selects them on the board

    def feed(self, data):
        self.buf += data
        parse_frames(self.buf, self._frame)

    def _frame(self, mic, seq, rate, pcm):
        if mic not in self.out:                             # still the previously selected microphone
            return
        if mic in self.last:
            self.stats["lost"] += (seq - self.last[mic] - 1) & 0xFFFF
        self.last[mic] = seq
        self.stats["frames"] += 1
        self.out[mic].put(pcm.astype(np.float32) / 32768)


def cable_source(port, out, stats, stop, mic=1, pause=None):
    """Streams from a serial port until the event `stop` is set. out and mic: see Receiver.
    While the event `pause` is set the board sends nothing and its LED is off."""
    import serial
    rx, ping, told = Receiver(out, stats, mic), 0.0, False
    with serial.Serial(port, _baud.get(port, BAUDS[0]), timeout=0.05, exclusive=True) as s:
        while not stop.is_set():
            if pause and pause.is_set():
                s.write(b"X")
                while pause.is_set() and not stop.wait(0.05):
                    pass
                s.reset_input_buffer()
                rx, ping = Receiver(out, stats, mic), 0.0   # the board counts its frames from 0 again
                continue
            if time.time() - ping > 1:
                s.write(rx.command + b"S")                  # choose the microphone, start / keep the stream alive
                ping = time.time()
                if not stats["frames"] and not told:
                    print("Waiting for the board (after power-up it records first)...", flush=True)
                    told = True
            data = s.read(4096)
            if data:
                rx.feed(data)
        s.write(b"X")


def wifi_source(host, out, stats, stop, mic=1, pause=None):
    """The same over Wi-Fi. Reconnects if the link drops. host may be "name" or "name:port"."""
    told = 0.0
    while not stop.is_set():
        if pause and pause.is_set():
            stop.wait(0.05)
            continue
        try:
            s = socket.create_connection(_address(host), timeout=5)
        except OSError:
            if time.time() - told > 20:
                print(f"Looking for the board at {host} (is this PC on the same Wi-Fi?)", flush=True)
                told = time.time()
            stop.wait(2)
            continue
        with s:
            s.settimeout(3)
            rx = Receiver(out, stats, mic)
            try:
                s.sendall(rx.command)
                while not stop.is_set() and not (pause and pause.is_set()):
                    data = s.recv(8192)
                    if not data:
                        break
                    rx.feed(data)
            except OSError:
                pass
        if not stop.is_set() and not (pause and pause.is_set()):
            print("Wi-Fi link to the board lost, reconnecting...", flush=True)
            stop.wait(0.5)


def source_for(mic):
    """The function and address that deliver this entry of scan()."""
    return cable_source if mic["link"] == "cable" else wifi_source


class Tagged:
    """Passes sound on to a shared queue together with the number of its microphone."""

    def __init__(self, q, i):
        self.q, self.i = q, i

    def put(self, x):
        self.q.put((self.i, x))


def start_sources(mics, outs, stats, stop, on_error=None, pause=None):
    """Streams several entries of scan() at the same time, entry k into outs[k]. Returns one thread per board."""
    boards = {}
    for m, out in zip(mics, outs):
        boards.setdefault((source_for(m), m["addr"]), {})[m["index"]] = out

    def run(source, addr, out):
        try:
            source(addr, out, stats, stop, pause=pause)
        except Exception as e:
            (on_error or print)(f"{addr}: {e}")
    threads = [threading.Thread(target=run, args=(src, addr, out), daemon=True) for (src, addr), out in boards.items()]
    for t in threads:
        t.start()
    return threads


# ---------------------------------------------------------------- finding boards
def _address(host):
    name, _, port = host.partition(":")
    return name, int(port or TCP_PORT)


def _wait_description(read, seconds=0.6):
    buf, t0 = b"", time.time()
    while time.time() - t0 < seconds:
        buf += read()
        m = DESCRIPTION.search(buf)
        if m:
            try:
                return json.loads(m.group(1))
            except ValueError:
                return None
    return None


_baud = {}                                                  # port: speed at which its board answered


def ask_cable(port):
    """-> the board's description, None (no answer) or "busy"."""
    import serial
    try:
        for baud in sorted(BAUDS, key=lambda b: b != _baud.get(port)):      # the speed that worked last time first
            with serial.Serial(port, baud, timeout=0.05, exclusive=True) as s:
                s.reset_input_buffer()
                s.write(b"?")
                info = _wait_description(lambda: s.read(512))
            if info:
                _baud[port] = baud
                return info
        return None
    except (serial.SerialException, OSError):
        return "busy"


_known_wifi = {}


def ask_wifi(host):
    """-> the board's description or None. A board that answered once is not disturbed again."""
    try:
        ip = socket.getaddrinfo(_address(host)[0], None, socket.AF_INET)[0][4][0]
        if (host, ip) not in _known_wifi:
            with socket.create_connection(_address(host), timeout=2) as s:
                s.settimeout(1)
                s.sendall(b"?")
                info = _wait_description(lambda: s.recv(4096), 2)
            if not info:
                return None
            _known_wifi[host, ip] = info
        return _known_wifi[host, ip]
    except OSError:
        return None


def scan(ports=(), hosts=()):
    """-> list of microphones. Entries with ready=False only explain why a board cannot be used yet.
    ports: extra serial ports (boards with another USB chip). hosts: extra Wi-Fi addresses."""
    from serial.tools import list_ports
    found, out, names = {p.device: None for p in list_ports.comports() if (p.vid, p.pid) in USB_IDS}, [], set()
    found.update(dict.fromkeys(ports))

    def add(info, link, addr, where):
        names.add(info["name"])
        for i, m in enumerate(info["mics"]):
            out.append({"label": f"{m['name']}  -  {info['name']}, {where}" + ("" if m["ok"] else "  (no signal at start-up)"),
                        "name": m["name"], "board": info["name"], "link": link, "addr": addr, "index": i + 1, "ready": True})

    for port in sorted(found):
        info = ask_cable(port)
        if isinstance(info, dict):
            add(info, "cable", port, "USB cable")
        else:
            why = "in use by another program" if info == "busy" else "no answer. A board that was just plugged in needs up to 2 minutes"
            out.append({"label": f"{port}: {why}", "ready": False, "addr": port})
    for host in dict.fromkeys([*hosts, *WIFI_NAMES]):
        info = ask_wifi(host)
        if info and info["name"] not in names:
            add(info, "wifi", host, "Wi-Fi")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", action="append", default=[], help="also ask this serial port")
    ap.add_argument("--wifi", action="append", default=[], metavar="ADDRESS")
    a = ap.parse_args()
    for m in scan(a.port, a.wifi) or [{"label": "No boards found. Plug in the board's USB cable."}]:
        print(m["label"])


if __name__ == "__main__":
    main()
