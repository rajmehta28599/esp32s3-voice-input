"""The live audio format and both links, against a simulated board."""
import os
import queue
import socket
import threading
import time
import wave

import numpy as np
import pytest

import board_link
import simulate_board
from simulate_board import frame


def collect(data, chunk=7, mic=1):
    q, stats = queue.Queue(), {"frames": 0, "lost": 0}
    rx = board_link.Receiver(q, stats, mic)
    for i in range(0, len(data), chunk):
        rx.feed(data[i:i + chunk])
    return [q.get() for _ in range(q.qsize())], stats


def test_frames_survive_any_chunking_and_start_up_text():
    pcm = [np.arange(320) + i for i in range(5)]
    data = b"I (300) boot: ESP-IDF\nMIC" + b"".join(frame(i, p) for i, p in enumerate(pcm))
    for chunk in (1, 7, 652, 100000):
        got, stats = collect(data, chunk)
        assert stats == {"frames": 5, "lost": 0}
        assert all(np.array_equal(np.round(g * 32768), p) for g, p in zip(got, pcm))


def test_audio_that_looks_like_a_header_is_not_split():
    tricky = np.frombuffer(b"MICF" * 160, "<i2")
    got, stats = collect(b"".join(frame(i, tricky) for i in range(4)))
    assert stats == {"frames": 4, "lost": 0}


def test_damage_costs_only_the_damaged_frame():
    f = [bytearray(frame(i, np.full(320, i))) for i in range(6)]
    f[2][:4] = b"XXXX"                                      # header destroyed
    got, stats = collect(b"".join(f))
    assert stats == {"frames": 5, "lost": 1}


def test_lost_frames_are_counted_also_when_the_counter_wraps():
    got, stats = collect(b"".join(frame(s, np.zeros(320)) for s in (65534, 65535, 0, 3)))
    assert stats == {"frames": 4, "lost": 2}


def test_frames_of_the_previous_microphone_are_dropped():
    data = frame(0, np.ones(320), mic=1) + frame(1, np.ones(320), mic=2) + frame(2, np.ones(320), mic=2)
    assert collect(data, mic=2)[1] == {"frames": 2, "lost": 0}


@pytest.fixture
def wifi_board(tmp_path):
    path = tmp_path / "tone.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes((8000 * np.sin(np.arange(8000) * 0.3)).astype("<i2").tobytes())
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    threading.Thread(target=simulate_board.serve, args=([path], port, 0.5), daemon=True).start()
    time.sleep(0.3)
    return f"127.0.0.1:{port}"


def test_wifi_board_is_found_and_streams(wifi_board, monkeypatch):
    pytest.importorskip("soundfile")
    monkeypatch.setattr(board_link, "WIFI_NAMES", [])
    monkeypatch.setattr(board_link, "USB_IDS", set())
    (mic,) = board_link.scan(hosts=[wifi_board])
    assert mic["ready"] and mic["name"] == "SIMULATED" and mic["board"] == "simulated-board"
    q, stats, stop = queue.Queue(), {"frames": 0, "lost": 0}, threading.Event()
    th = threading.Thread(target=board_link.source_for(mic), args=(mic["addr"], q, stats, stop, mic["index"]))
    th.start()
    time.sleep(1.5)
    stop.set()
    th.join(4)
    assert not th.is_alive() and 60 <= stats["frames"] <= 90 and stats["lost"] == 0


@pytest.mark.skipif(os.name == "nt", reason="needs a pseudo terminal")
def test_cable_board_is_found_and_streams():
    import pty
    import tty
    board, pc = pty.openpty()
    tty.setraw(board)
    tty.setraw(pc)
    seen, alive = bytearray(), True

    def firmware():                                         # answers '?', streams after 'S', stops after 'X'
        seq, on, mic = 0, False, 1
        os.set_blocking(board, False)
        while alive:
            try:
                for c in os.read(board, 64):
                    seen.append(c)
                    mic = c - 48 if c in b"12" else mic
                    on = True if c == ord("S") else False if c == ord("X") else on
                    if c == ord("?"):
                        os.write(board, b'\n#BOARD {"name":"b","mics":[{"name":"A","ok":true},{"name":"B","ok":false}],"wifi":false}\n')
            except BlockingIOError:
                pass
            if on:
                os.write(board, frame(seq, np.full(320, 5), mic))
                seq += 1
            time.sleep(0.02)
    th = threading.Thread(target=firmware)
    th.start()
    port = os.ttyname(pc)
    try:
        info = board_link.ask_cable(port)
        assert [m["ok"] for m in info["mics"]] == [True, False]
        q, stats, stop = queue.Queue(), {"frames": 0, "lost": 0}, threading.Event()
        src = threading.Thread(target=board_link.cable_source, args=(port, q, stats, stop, 2))
        src.start()
        time.sleep(1)
        stop.set()
        src.join(3)
        time.sleep(0.1)
        assert stats["frames"] > 20 and stats["lost"] == 0 and b"2S" in seen and seen.endswith(b"X")
    finally:
        alive = False
        th.join()


def test_missing_board_is_reported_not_raised():
    assert board_link.ask_cable("/dev/does-not-exist") == "busy"
    assert board_link.ask_wifi("127.0.0.1:9") is None


def test_three_microphones_of_one_board_arrive_separately():
    out, stats = {i: queue.Queue() for i in (1, 2, 3)}, {"frames": 0, "lost": 0}
    rx = board_link.Receiver(out, stats)
    assert rx.command == b"A"
    rx.feed(b"".join(frame(s, np.full(320, 100 * m + s), m) for s in range(10) for m in (1, 2, 3)))
    assert stats == {"frames": 30, "lost": 0}
    for m, q in out.items():
        assert [round(q.get()[0] * 32768) for _ in range(10)] == [100 * m + s for s in range(10)]


def test_the_speed_of_the_board_is_found_and_remembered(monkeypatch):
    serial = pytest.importorskip("serial")
    opened = []

    class Port:                                             # a board with three microphones: only the fast speed works
        def __init__(self, port, baud, **_):
            opened.append(baud)
            self.baud, self.asked = baud, False

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def reset_input_buffer(self):
            pass

        def write(self, data):
            self.asked = data == b"?"

        def read(self, _):
            time.sleep(0.01)
            return b'\n#BOARD {"name":"b","mics":[],"wifi":false}\n' if self.asked and self.baud == 2000000 else b"\x00\xf8"
    monkeypatch.setattr(serial, "Serial", Port)
    monkeypatch.setattr(board_link, "_baud", {})
    assert board_link.ask_cable("p")["name"] == "b" and opened == [921600, 2000000]
    assert board_link.ask_cable("p")["name"] == "b" and opened[2:] == [2000000]
