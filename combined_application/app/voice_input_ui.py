#!/usr/bin/env python3
"""
Voice input window.         python voice_input_ui.py
Microphone test only:       python voice_input_ui.py --test

Pick a microphone and a mode, press Start. Every sentence appears as a message: what was heard, which filter was
used, and the reply. "Original" and "Filtered" play the sentence before and after the filter.
"""
import argparse
import os
import queue
import sys
import tempfile
import threading
import time

import numpy as np
from PySide6.QtCore import QObject, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QMainWindow, QMessageBox, QProgressBar, QPushButton, QRadioButton, QScrollArea,
                               QSlider, QVBoxLayout, QWidget)

import board_link
import cloud
from assistant import DATA, Assistant, choose_engine, load_menu
from audio_out import MicPlayer, play_file, write_wav
from filters import NAMES, live_filter
from listener import Group
from mic_score import CORRECT, SILENT, WRONG, MicScore
from nlu import fold

ALL = "All microphones"
OFF = "Microphone input is off. Press the button to speak."
MISS = "I said it: count as not recognised"


def db(x):
    return 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-6)


def play_clip(x):
    """Plays a short sound without blocking the window."""
    def run():
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        write_wav(path, x * min(30.0, 0.5 / (np.abs(x).max() + 1e-6)))
        try:
            play_file(path)
        finally:
            os.unlink(path)
    threading.Thread(target=run, daemon=True).start()


class Pipe:
    """Receives the audio of one microphone: filters it, measures it, plays it, and passes both versions on."""

    def __init__(self, eng, q, i):
        self.eng, self.q, self.i, self.name, self.filt, self.dead = eng, q, i, None, None, 0

    def put(self, x):
        e = self.eng
        if self.name != e.filter:
            self.name, self.filt = e.filter, live_filter(e.filter)
        y = self.filt.process(x)
        if e.player and self.i == e.play_mic:
            e.player.gain = e.volume
            if e.monitor and not e.talking:
                e.player.feed(y)
        e.raw_db[self.i], e.out_db[self.i], e.fresh[self.i] = db(x - x.mean()), db(y), time.time()
        # a broken wire gives a flat line or full-scale values, never room noise
        self.dead = self.dead + 1 if x.max() - x.min() < 2 / 32768 or abs(x.mean()) > 0.8 else 0
        e.stuck[self.i] = self.dead >= 100                      # 2 s
        if self.dead == 100:
            e.dead.emit(self.i)
        self.q.put((self.i, x, y))


class Engine(QObject):
    status, message, stopped, squeal, dead = Signal(str), Signal(dict), Signal(str), Signal(), Signal(int)

    def __init__(self, engine="auto", mute=False, log=False):
        super().__init__()
        self.filter, self.mode, self.monitor, self.volume = "off", "listen", True, 12.0      # mode: listen, order, test
        self.raw_db, self.out_db, self.fresh, self.stuck = [], [], [], []        # one value per microphone
        self.why_dead, self.busy = "", False                # busy: a sentence is being recognised
        self.pause, self.play_mic = threading.Event(), 0            # pause: microphone input is off. play_mic: the one played live
        self.stats, self.player, self.assistant, self.talking = {"frames": 0, "lost": 0}, None, None, False
        self.want, self.mute, self.log, self.stop_ev, self.thread = engine, mute, log, threading.Event(), None
        self.kind, self.load_lock = self.find_engine(), threading.Lock()
        # load the recogniser now: doing it while audio runs would make the live sound stutter
        threading.Thread(target=self._preload, daemon=True).start()

    def _preload(self):
        try:
            self._load()
        except Exception:
            pass                                                # Start tries again and shows the reason

    def find_engine(self):
        return choose_engine(self.want)

    def running(self):
        return bool(self.thread and self.thread.is_alive())

    def start(self, mics):
        n = len(mics)
        self.raw_db, self.out_db, self.fresh, self.stuck = [-90.0] * n, [-90.0] * n, [0.0] * n, [False] * n
        self.stop_ev = threading.Event()
        self.thread = threading.Thread(target=self._run, args=(mics, self.stop_ev), daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_ev.set()

    def _load(self):
        with self.load_lock:
            self._load_now()

    def _load_now(self):
        kind = self.find_engine()
        if self.assistant is None or self.kind != kind:
            self.kind = kind
            assistant = Assistant(kind, mute=self.mute, log=self.log)
            assistant.emit = self._event
            say = assistant.say

            def talk(text, lang):
                self.talking = True                             # do not play the mic over our own reply
                self.status.emit("Replying...")
                try:
                    say(text, lang)
                finally:
                    self.talking = False
            assistant.say = talk
            self.assistant = assistant

    def _event(self, ev):
        self.message.emit(dict(ev))

    def _run(self, mics, stop):
        why, fail, q, self.stats = "", [], queue.Queue(), {"frames": 0, "lost": 0}
        one = len(mics) == 1
        self.player = MicPlayer(self.volume, on_squeal=self.squeal.emit)
        sources = board_link.start_sources(mics, [Pipe(self, q, i) for i in range(len(mics))], self.stats, stop,
                                            fail.append, self.pause)
        try:
            if self.assistant is None:
                self.status.emit("Loading speech recognition, about 15 seconds...")
            self._load()
            while not q.empty():
                q.get()
            ears, calm, t0, was_off = Group(len(mics)), False, time.time(), False
            self.status.emit("Measuring the room, please stay quiet for 3 seconds...")
            while not stop.is_set():
                if not any(t.is_alive() for t in sources):
                    raise RuntimeError("The connection to the microphone was lost. " + " ".join(fail))
                if self.pause.is_set():
                    t0, was_off = time.time(), True
                elif was_off:                                   # on again: do not join old and new sound
                    was_off = False
                    ears.reset()
                    self.status.emit("Listening. Speak now." if calm else "Measuring the room, please stay quiet for 3 seconds...")
                try:
                    i, x, y = q.get(timeout=0.3)
                except queue.Empty:
                    if not self.stats["frames"] and time.time() - t0 > 8:
                        raise RuntimeError("No sound arrives from this microphone. If the board was just plugged in, "
                                           "wait until it has finished starting (about 2 minutes).")
                    continue
                takes = ears.feed(i, x, y)
                if not calm and ears.ready():
                    calm = True
                    self.status.emit("Listening. Speak now.")
                if takes is None:
                    continue
                for t, m in zip(takes, mics):
                    t["mic"] = m["name"]
                self.busy = True
                self.status.emit("Recognising...")
                info = {"board": ", ".join(dict.fromkeys(m["board"] for m in mics)), "filter": self.filter,
                        "clips": [(t["raw"], t["x"]) for t in takes]}
                mode = self.mode
                self.assistant.turn(takes[0]["x"] if one and mode != "test" else takes, mic=mics[0]["name"],
                                    order=mode == "order", test=mode == "test", info=info)
                if mode == "order":
                    while not q.empty():                        # drop what the microphones heard of our own reply
                        q.get()
                    ears.reset()
                self.busy = False
                self.status.emit(OFF if self.pause.is_set() else "Listening. Speak now.")
        except Exception as e:
            why = str(e) or repr(e)
        self.busy = False
        stop.set()
        for t in sources:
            t.join(3)
        self.player.close()
        self.player = None
        self.stopped.emit(why)


class Combo(QComboBox):
    """The style sheet removes the arrow, so draw one."""

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#b9c1d1"), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        x, y = self.width() - 18, self.height() / 2
        p.drawPolyline([QPointF(x - 5, y - 2.5), QPointF(x, y + 2.5), QPointF(x + 5, y - 2.5)])


class Message(QFrame):
    def __init__(self, ev, filters):
        super().__init__()
        self.setObjectName("msg")
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(4)
        langs = {"en": "English", "hi": "Hindi", "gu": "Gujarati"}
        head = [ev["time"], ev.get("mic", "")]
        if ev.get("filter", "off") != "off":
            head.append(filters[ev["filter"]].split(" (")[0])
        if not ev["error"]:
            head += [langs.get(ev["lang"], ev["lang"]), f"{ev['secs']:.1f} s"]
        box.addWidget(self._text("  ·  ".join(h for h in head if h), "meta"))
        if ev["error"]:
            box.addWidget(self._text(ev["error"], "bad"))
            return
        if ev["mode"] == "test":
            box.addWidget(self._text(f"Sentence:  {ev['said']}" if ev["counted"] else f"Not counted, this is not like the sentence:  {ev['said']}",
                                     "heard" if ev["counted"] else "meta"))
            self._mics(box, ev)
            return
        box.addWidget(self._text(ev["heard"] or "(speech, but no words recognised)", "heard"))
        if fold(ev["plain"]) != fold(ev["heard"]):
            box.addWidget(self._text("Without menu hints:  " + (ev["plain"] or "nothing"), "meta"))
        if ev["mode"] == "order":
            box.addWidget(self._text("→  " + ev["reply"] if ev["reply"] else "Not an order, no answer", "reply" if ev["reply"] else "meta"))
        if ev["final"]:
            box.addWidget(self._text("✓  Order saved", "good"))
        if ev.get("mics"):
            self._mics(box, ev)
        elif ev.get("clips"):
            row = QHBoxLayout()
            for label, x in zip(("▶  Original", "▶  Filtered"), ev["clips"][0]):
                if label == "▶  Filtered" and ev["filter"] == "off":
                    continue
                b = QPushButton(label)
                b.setObjectName("small")
                b.clicked.connect(lambda _=False, x=x: play_clip(x))
                row.addWidget(b)
            row.addStretch()
            box.addLayout(row)

    def _mics(self, box, ev):
        """What every microphone heard, one line each."""
        grid = QGridLayout()
        grid.setVerticalSpacing(2)
        grid.setHorizontalSpacing(14)
        grid.setColumnStretch(2, 1)
        for i, (m, clip) in enumerate(zip(ev["mics"], ev["clips"])):
            said = m["heard"] or ("no words recognised" if m["ok"] else "too quiet at this microphone")
            mark = (m["mark"] if ev["counted"] else "") if ev["mode"] == "test" else "used" if m["used"] else ""
            name = {CORRECT: "cellgood", "used": "reply", WRONG: "bad"}.get(mark, "meta")
            for k, t in enumerate((m["mic"], f"{m['db']:.0f} dB" if m["db"] > 0 else "", said, mark)):
                grid.addWidget(self._text(t, name), i, k)
            if len(clip[0]):
                b = QPushButton("▶")
                b.setAccessibleName("Play " + m["mic"])
                b.setObjectName("small")
                b.clicked.connect(lambda _=False, x=clip[1]: play_clip(x))
                grid.addWidget(b, i, 4)
        box.addLayout(grid)

    @staticmethod
    def _text(t, name):
        w = QLabel(t)
        w.setObjectName(name)
        w.setWordWrap(True)
        w.setTextFormat(Qt.PlainText)
        w.setTextInteractionFlags(Qt.TextSelectableByMouse)
        return w


CSS = """
QMainWindow, QWidget#page, QDialog, QMessageBox { background: #14161c; }
QWidget { color: #e8eaf0; font-size: 14px; }
QFrame#header { background: #1b1e27; border-bottom: 1px solid #2d3240; }
QFrame#panel { background: #1b1e27; border: 1px solid #2d3240; border-radius: 12px; }
QFrame#msg { background: #1b1e27; border: none; border-left: 3px solid #6ea8ff; border-radius: 4px; }
QFrame#modes { background: #101218; border-radius: 10px; }
QLabel#brand { font-size: 18px; font-weight: 700; }
QLabel#title { font-size: 13px; font-weight: 600; color: #b9c1d1; }
QLabel#status { font-size: 20px; font-weight: 600; }
QLabel#meta { font-size: 12px; color: #9aa4b8; }
QLabel#heard { font-size: 18px; }
QLabel#say { font-size: 30px; font-weight: 600; color: #a9caff; }
QLabel#cell { font-size: 15px; }
QLabel#cellgood { font-size: 15px; font-weight: 600; color: #5fd6a8; }
QLabel#cellbad { font-size: 15px; font-weight: 600; color: #ff8f86; }
QLabel#reply { font-size: 15px; color: #a9caff; }
QLabel#good { font-weight: 600; color: #5fd6a8; }
QLabel#bad { color: #ff8f86; }
QRadioButton { spacing: 0; padding: 8px 18px; border: 1px solid transparent; border-radius: 8px; color: #b9c1d1; font-weight: 600; }
QRadioButton::indicator { width: 0; height: 0; border: none; background: transparent; image: none; }
QRadioButton:hover { color: #ffffff; }
QRadioButton:checked { background: #2f3a52; color: #ffffff; }
QRadioButton:focus { border-color: #6ea8ff; }
QCheckBox { spacing: 10px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 2px solid #7d879b; border-radius: 5px; background: #101218; }
QCheckBox::indicator:checked { background: #6ea8ff; border-color: #6ea8ff; }
QCheckBox:focus { color: #a9caff; }
QToolTip { background: #262b37; color: #e8eaf0; border: 1px solid #3a4153; padding: 4px; }
QPushButton { background: #262b37; border: 1px solid #3a4153; border-radius: 8px; padding: 8px 14px; }
QPushButton:hover { background: #303746; }
QPushButton:focus, QComboBox:focus { border-color: #6ea8ff; }
QPushButton:disabled { color: #6f788b; background: #1f232d; border-color: #2d3240; }
QPushButton#small { padding: 4px 12px; font-size: 12px; border-radius: 6px; }
QPushButton#go { background: #6ea8ff; color: #0d1420; border-color: #6ea8ff; font-weight: 700; min-width: 70px; }
QPushButton#go:hover { background: #8dbbff; }
QPushButton#go:focus { border-color: #ffffff; }
QPushButton#go:disabled { background: #37425a; color: #94a0b8; border-color: #37425a; }
QPushButton#go[on="true"] { background: #ff8f86; border-color: #ff8f86; }
QPushButton#input { font-weight: 600; min-width: 80px; }
QPushButton#input[live="true"] { background: #17362c; border-color: #5fd6a8; color: #5fd6a8; }
QComboBox, QLineEdit { background: #262b37; border: 1px solid #3a4153; border-radius: 8px; padding: 7px 10px; }
QComboBox:disabled { color: #8a93a6; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox QAbstractItemView { background: #262b37; color: #e8eaf0; selection-background-color: #3b4a69; selection-color: #ffffff; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: #3a4153; border-radius: 5px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { background: none; height: 0; }
QSlider::groove:horizontal { background: #343b4b; height: 4px; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #6ea8ff; border-radius: 2px; }
QSlider::handle:horizontal { background: #e8eaf0; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }
QProgressBar { background: #101218; border: none; border-radius: 5px; min-height: 10px; max-height: 10px; }
QProgressBar::chunk { border-radius: 5px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #4d7fd1, stop:1 #5fd6a8); }
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
"""


class Window(QMainWindow):
    scanned, key_done = Signal(list), Signal(str)

    def __init__(self, engine="auto", mute=False, log=False, ports=(), hosts=(), test=False):
        super().__init__()
        self.setWindowTitle("Voice Input Studio")
        self.resize(1180, 760)
        self.eng, self.filters, self.mics, self.scanning = Engine(engine, mute, log), NAMES, [], False
        self.ports, self.hosts = ports, hosts
        self.score = MicScore(load_menu(), DATA / "mic_tests")
        page = QWidget(objectName="page")
        self.setCentralWidget(page)
        root = QVBoxLayout(page)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._header())
        body = QHBoxLayout()
        body.setContentsMargins(20, 18, 20, 18)
        body.setSpacing(18)
        body.addLayout(self._live_view(), 1)
        body.addWidget(self._settings())
        root.addLayout(body, 1)
        self.set_input(True)

        self.test.setChecked(test)
        self.eng.status.connect(self.state.setText)
        self.eng.message.connect(self.add)
        self.eng.stopped.connect(self.on_stop)
        self.eng.squeal.connect(self.on_squeal)
        self.eng.dead.connect(self.on_dead)
        self.scanned.connect(self.show_mics)
        self.key_done.connect(self.on_key)
        self.show_engine()
        self.t1 = QTimer(self, interval=80, timeout=self.levels)
        self.t1.start()
        self.t2 = QTimer(self, interval=6000, timeout=self.scan)
        self.t2.start()
        self.scan()

    # ---- parts of the window
    def _header(self):
        """Name, modes, microphone switch and start button."""
        head = QFrame(objectName="header")
        h = QHBoxLayout(head)
        h.setContentsMargins(20, 12, 20, 12)
        h.setSpacing(10)
        h.addWidget(QLabel("Voice Input Studio", objectName="brand"))
        h.addStretch()
        modes = QFrame(objectName="modes")
        m = QHBoxLayout(modes)
        m.setContentsMargins(4, 4, 4, 4)
        m.setSpacing(2)
        self.listen, self.ai, self.test = QRadioButton("Transcribe"), QRadioButton("Assistant"), QRadioButton("Compare mics")
        self.listen.setToolTip("Write down what is said")
        self.ai.setToolTip("Example application: takes orders and answers aloud")
        self.test.setToolTip("Read sentences aloud and see which microphone is understood")
        self.listen.setChecked(True)
        for b in (self.listen, self.ai, self.test):
            b.toggled.connect(self.set_mode)
            m.addWidget(b)
        h.addWidget(modes)
        h.addStretch()
        self.input = QPushButton(objectName="input")
        self.input.setToolTip("Switch the microphones off and on without stopping")
        self.input.clicked.connect(lambda: self.set_input(not self.input_on))
        self.off_timer = QTimer(self, singleShot=True, timeout=self.input_off)
        h.addWidget(self.input)
        self.go = QPushButton("Start", objectName="go")
        self.go.clicked.connect(self.toggle)
        h.addWidget(self.go)
        return head

    def _live_view(self):
        """Status, levels and everything that was said."""
        left = QVBoxLayout()
        left.setSpacing(14)
        top = QFrame(objectName="panel")
        g = QGridLayout(top)
        g.setContentsMargins(20, 16, 20, 16)
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(8)
        self.state = QLabel("Ready", objectName="status")
        self.state.setWordWrap(True)
        g.addWidget(self.state, 0, 0, 1, 3)
        self.bars, self.bar_names, self.bar_grid = [], None, g
        g.setColumnStretch(1, 1)
        left.addWidget(top)
        self.cart_box = QFrame(objectName="panel")
        c = QHBoxLayout(self.cart_box)
        c.setContentsMargins(20, 10, 12, 10)
        self.cart = QLabel("Order: empty")
        self.cart.setWordWrap(True)
        c.addWidget(self.cart, 1)
        b = QPushButton("Reset order", objectName="small")
        b.clicked.connect(self.clear_cart)
        c.addWidget(b)
        self.cart_box.setVisible(False)
        left.addWidget(self.cart_box)
        left.addWidget(self._test_box())
        row = QHBoxLayout()
        row.addWidget(QLabel("Transcript", objectName="title"))
        row.addStretch()
        b = QPushButton("Clear", objectName="small")
        b.clicked.connect(self.clear_messages)
        row.addWidget(b)
        left.addLayout(row)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        self.list = QVBoxLayout(inner)
        self.list.setContentsMargins(0, 0, 8, 0)
        self.list.setSpacing(10)
        self.empty = QLabel("Press Start and speak. Every sentence appears here.", objectName="meta")
        self.empty.setWordWrap(True)
        self.list.addWidget(self.empty)
        self.list.addStretch()
        self.scroll.setWidget(inner)
        left.addWidget(self.scroll, 1)
        return left

    def _settings(self):
        """Microphone, live sound, filter and speech engine."""
        side = QFrame(objectName="panel")
        side.setFixedWidth(290)
        s = QVBoxLayout(side)
        s.setContentsMargins(18, 16, 18, 16)
        s.setSpacing(8)

        def note(text=""):
            n = QLabel(text, objectName="meta")
            n.setWordWrap(True)
            s.addWidget(n)
            return n
        row = QHBoxLayout()
        row.addWidget(QLabel("Input", objectName="title"))
        row.addStretch()
        self.refresh = QPushButton("Rescan", objectName="small")
        self.refresh.clicked.connect(self.scan)
        row.addWidget(self.refresh)
        s.addLayout(row)
        self.mic = Combo()
        self.mic.setAccessibleName("Microphone")
        self.picked = False                                             # the user has chosen a microphone
        self.mic.activated.connect(lambda _: setattr(self, "picked", True))
        self.mic.currentIndexChanged.connect(lambda _: self.show_bars())
        self.mic.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        s.addWidget(self.mic)
        self.note = note("Looking for boards...")
        s.addSpacing(14)
        s.addWidget(QLabel("Monitor", objectName="title"))
        self.hear = QCheckBox("Listen live on this PC")
        self.hear.setChecked(True)
        self.hear.toggled.connect(self.set_monitor)
        s.addWidget(self.hear)
        self.play = Combo()
        self.play.setAccessibleName("Microphone to play live")
        self.play.currentIndexChanged.connect(lambda i: setattr(self.eng, "play_mic", max(0, i)))
        s.addWidget(self.play)
        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(1, 40)
        self.vol.setValue(12)
        self.vol.setAccessibleName("Live volume")
        self.vol.setToolTip("Volume")
        self.vol.valueChanged.connect(lambda v: setattr(self.eng, "volume", float(v)))
        s.addWidget(self.vol)
        self.tip = note("Use headphones. Next to a loudspeaker it would squeal.")
        s.addSpacing(14)
        s.addWidget(QLabel("Sound filter", objectName="title"))
        self.filt = Combo()
        self.filt.setAccessibleName("Sound filter")
        for k, v in self.filters.items():
            self.filt.addItem(v, k)
        self.filt.currentIndexChanged.connect(lambda _: setattr(self.eng, "filter", self.filt.currentData()))
        s.addWidget(self.filt)
        note("Clearer for your ears. Recognition works best with the filter off.")
        s.addStretch()
        s.addWidget(QLabel("Speech engine", objectName="title"))
        self.lang = note()
        self.key = QPushButton("Add cloud key")
        self.key.clicked.connect(self.ask_key)
        s.addWidget(self.key)
        return side

    # ---- microphone test
    def _test_box(self):
        self.test_box = QFrame(objectName="panel")
        v = QVBoxLayout(self.test_box)
        v.setContentsMargins(20, 14, 20, 14)
        self.say_no = QLabel(objectName="title")
        self.say = QLabel(objectName="say")
        self.say.setWordWrap(True)
        v.addWidget(self.say_no)
        v.addWidget(self.say)
        row = QHBoxLayout()
        self.miss = QPushButton(MISS, objectName="small")
        self.miss.clicked.connect(self.ask_missed)
        self.miss_timer = QTimer(self, singleShot=True, timeout=self.count_missed)
        row.addWidget(self.miss)
        for text, do in (("Undo last result", self.score.undo), ("Skip sentence", self.score.skip), ("New test", self.score.new)):
            b = QPushButton(text, objectName="small")
            b.clicked.connect(lambda _=False, do=do: (self.end_missed(), do(), self.show_score()))
            row.addWidget(b)
        row.addStretch()
        v.addLayout(row)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(18)
        v.addLayout(self.grid)
        self.saved = QLabel(objectName="meta")
        self.saved.setWordWrap(True)
        self.saved.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.saved)
        self.test_box.setVisible(False)
        self.show_score()
        return self.test_box

    def ask_missed(self):
        """The sentence may still be on its way through the recogniser, so wait for that before counting it as missed."""
        self.miss.setEnabled(False)
        self.miss.setText("Waiting for the recogniser...")
        self.miss_timer.start(3000)

    def count_missed(self):
        if self.eng.busy:
            self.miss_timer.start(300)
            return
        self.end_missed()
        self.score.missed([m["name"] for m in self.chosen()], self.eng.filter)
        self.show_score()

    def end_missed(self):
        self.miss_timer.stop()
        self.miss.setEnabled(True)
        self.miss.setText(MISS)

    def set_mode(self, _=None):
        self.eng.mode = "test" if self.test.isChecked() else "order" if self.ai.isChecked() else "listen"
        self.cart_box.setVisible(self.eng.mode == "order")
        self.test_box.setVisible(self.eng.mode == "test")

    def show_score(self):
        s = self.score
        turn, k = divmod(s.at, len(s.sentences))
        self.say_no.setText(f"Say this sentence   ({k + 1} of {len(s.sentences)}" + (f", round {turn + 1})" if turn else ")"))
        self.say.setText(s.sentence)
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            w.hide()                                                    # deleteLater() alone leaves it visible for a moment
            w.deleteLater()
        rows = [("Microphone", "Last", "Correct", "Wrong", "Not heard", "Words right", "Voice above room")]
        for name, t in s.table().items():
            rows.append((name, t["last"], f"{t[CORRECT]} of {t['n']}  ({100 * t[CORRECT] / t['n']:.0f} %)", str(t[WRONG]), str(t[SILENT]),
                         f"{100 * t['words']:.0f} %", "" if t["db"] is None else f"{t['db']:.0f} dB"))
        for i, r in enumerate(rows):
            for k, t in enumerate(r):
                style = "meta" if i == 0 else {CORRECT: "cellgood", WRONG: "cellbad", SILENT: "cellbad"}.get(t, "cell") if k == 1 else "cell"
                self.grid.addWidget(QLabel(t, objectName=style), i, k)
        self.saved.setText(f"Saved in {s.file}" if s.rounds else "Read the sentence aloud. The next one appears when it has been recognised.")

    # ---- microphones
    def scan(self):
        if self.scanning or self.eng.running():
            return
        self.scanning = True

        def run():
            try:
                m = board_link.scan(self.ports, self.hosts)
            except Exception as e:
                m = [{"label": f"Could not look for boards: {e}", "ready": False}]
            self.scanned.emit(m)
        threading.Thread(target=run, daemon=True).start()

    def show_mics(self, found):
        self.scanning = False
        if self.eng.running():
            return
        ready = [m for m in found if m["ready"]]
        if [m["label"] for m in ready] != [m["label"] for m in self.mics] or not self.mics:
            old = self.mic.currentText()
            self.mic.clear()
            self.mics = ready
            for label in ([ALL] if len(ready) > 1 else []) + [m["label"] for m in ready]:
                self.mic.addItem(label)
            self.mic.setCurrentIndex(max(0, self.mic.findText(old) if self.picked else 0) if ready else -1)
        self.mics = ready
        self.show_bars()
        wait = [m["label"] for m in found if not m["ready"]]
        self.note.setText("\n".join(wait) if wait else "" if ready else "No board found. Plug in its USB cable.")
        self.note.setVisible(bool(self.note.text()))
        self.go.setEnabled(bool(ready))

    def chosen(self):
        """The selected microphone, or all of them."""
        return self.mics if self.mic.currentText() == ALL else [m for m in self.mics if m["label"] == self.mic.currentText()]

    def show_bars(self):
        """One level bar per microphone, or before and after the filter for a single one."""
        mics = self.chosen()
        names = [m["name"] for m in mics] if len(mics) > 1 else ["Microphone", "After filter"]
        if names == self.bar_names:
            return
        self.play.clear()
        self.play.addItems([m["name"] for m in mics])
        self.play.setVisible(len(mics) > 1)
        for row in self.bars:
            for w in row:
                self.bar_grid.removeWidget(w)
                w.hide()
                w.deleteLater()
        self.bars, self.bar_names = [], names
        for i, t in enumerate(names):
            bar = QProgressBar()
            bar.setRange(0, 70)
            bar.setTextVisible(False)
            bar.setAccessibleName(t + " level")
            val = QLabel("", objectName="meta")
            val.setFixedWidth(70)
            row = (QLabel(t, objectName="meta"), bar, val)
            for k, w in enumerate(row):
                self.bar_grid.addWidget(w, i + 1, k)
            self.bars.append(row)

    # ---- start / stop
    def toggle(self):
        if self.eng.running():
            self.go.setEnabled(False)
            self.state.setText("Stopping...")
            self.eng.stop()
            return
        mics = self.chosen()
        if not mics:
            return
        self.eng.pause.clear()
        self.eng.start(mics)
        self.mode_lock(True)
        self.set_input(True)
        self.state.setText("Connecting to the microphone...")

    def set_input(self, on):
        """The microphone button. Off: the boards send nothing and their LEDs are dark."""
        self.input_on, started = on, bool(self.go.property("on"))
        self.off_timer.stop()
        if on:
            if self.eng.pause.is_set() and started:
                self.state.setText("Switching the microphones on...")
            self.eng.pause.clear()
        elif started:
            self.off_timer.start(1600)                                      # let the last sentence be completed
        self.input.setEnabled(started)
        self.input.setText("Mic on" if on else "Mic off")
        self.input.setProperty("live", on and started)
        self.input.style().polish(self.input)

    def input_off(self):
        self.eng.pause.set()
        if not self.eng.busy:
            self.state.setText(OFF)

    def mode_lock(self, on):
        for w in (self.mic, self.refresh, self.key):
            w.setEnabled(not on)
        self.go.setText("Stop" if on else "Start")
        self.go.setProperty("on", on)
        self.go.style().polish(self.go)

    def on_stop(self, why):
        why, self.eng.why_dead = why or self.eng.why_dead, ""
        self.mode_lock(False)
        self.set_input(True)
        self.go.setEnabled(bool(self.mics))
        self.state.setText("Ready")
        self.show_engine()
        if why:
            self.state.setText("Stopped: " + why)
        QTimer.singleShot(500, self.scan)

    def set_monitor(self, on):
        self.eng.monitor = on
        if self.eng.player:
            self.eng.player.on = on
        self.tip.setText("Use headphones. Next to a loudspeaker it would squeal.")

    def on_dead(self, i):
        if len(self.eng.stuck) > 1:                                     # the others go on, its level bar says "no signal"
            return
        self.eng.why_dead = ("This microphone sends no signal: its line is stuck. Check its power, ground, clock and data "
                             "wires, then restart the board.")
        self.eng.stop()

    def on_squeal(self):
        self.hear.setChecked(False)
        self.tip.setText("Live sound was switched off because the loudspeaker was squealing. Use headphones, then tick it again.")

    def levels(self):
        e, on = self.eng, self.eng.running() and not self.eng.pause.is_set()
        several = on and len(e.raw_db) > 1
        now = e.raw_db if several else [e.raw_db[0], e.out_db[0]] if on and e.raw_db else []
        for i, (_, bar, val) in enumerate(self.bars):
            d = now[i] if i < len(now) else -90.0
            lost = several and (e.stuck[i] or time.time() - e.fresh[i] > 2)
            bar.setValue(0 if lost else int(max(0, min(70, d + 80))))
            val.setText("no signal" if lost else f"{d:.0f} dB" if d > -89 else "")

    # ---- messages
    def add(self, ev):
        if ev["mode"] == "test" and ev.get("mics"):
            ev["said"] = self.score.sentence
            ev["counted"] = self.score.judge(ev["mics"], ev["filter"])
            if ev["counted"]:
                self.end_missed()
            self.show_score()
        self.empty.setVisible(False)
        self.list.insertWidget(1, Message(ev, self.filters))            # newest on top
        while self.list.count() > 102:
            self.list.itemAt(self.list.count() - 2).widget().deleteLater()
            self.list.removeItem(self.list.itemAt(self.list.count() - 2))
        if ev.get("cart") is not None:
            self.cart.setText("Order:  " + (", ".join(ev["cart"]) or "empty"))

    def clear_messages(self):
        while self.list.count() > 2:
            self.list.takeAt(1).widget().deleteLater()
        self.empty.setVisible(True)

    def clear_cart(self):
        if self.eng.assistant:
            self.eng.assistant.clear()
        self.cart.setText("Order:  empty")

    # ---- speech service
    def show_engine(self):
        on = self.eng.find_engine() == "cloud"
        self.lang.setText("Sarvam cloud: English, Hindi, Gujarati" if on else
                          "Whisper on this PC: English, offline. A Sarvam AI key adds Hindi and Gujarati.")
        self.key.setText("Change cloud key" if on else "Add cloud key")

    def ask_key(self):
        k, ok = QInputDialog.getText(self, "Sarvam API key", "Create a key at https://indus.sarvam.ai/key-management and paste it here.\n"
                                     "It is checked, then saved privately on this PC.", QLineEdit.Password)
        if not ok:
            return
        self.key.setEnabled(False)
        self.lang.setText("Checking the key...")

        def run():
            try:
                cloud.save_key(k)
                self.key_done.emit("")
            except Exception as e:
                self.key_done.emit(str(e))
        threading.Thread(target=run, daemon=True).start()

    def on_key(self, err):
        self.key.setEnabled(not self.eng.running())
        if not err:
            self.eng.assistant = None                                       # use the new key from the next start
        self.show_engine()
        if err:
            QMessageBox.warning(self, "API key not saved", err)

    def closeEvent(self, e):
        self.eng.stop()
        if self.eng.thread:
            self.eng.thread.join(4)
        e.accept()


def main():
    ap = argparse.ArgumentParser(description="Voice input window.")
    ap.add_argument("--engine", choices=("auto", "cloud", "offline"), default="auto",
                    help="auto: cloud when an API key is saved, otherwise offline")
    ap.add_argument("--port", action="append", default=[], help="also ask this serial port")
    ap.add_argument("--wifi", action="append", default=[], metavar="ADDRESS", help="also look for a board at this address")
    ap.add_argument("--mute", action="store_true", help="do not play the spoken replies")
    ap.add_argument("--log", action="store_true", help="also keep the text of every sentence heard")
    ap.add_argument("--test", action="store_true", help="open with the microphone test")
    a, rest = ap.parse_known_args()
    app = QApplication(sys.argv[:1] + rest)
    app.setStyle("Fusion")
    app.setStyleSheet(CSS)
    w = Window(a.engine, a.mute, a.log, a.port, a.wifi, a.test)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
