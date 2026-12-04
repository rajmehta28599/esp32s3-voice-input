"""One sentence in, one reply out: recognition, order conversation, spoken answer, saved order."""
import datetime
import json
import os
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

from audio_out import play_file
from cloud import CloudError, Sarvam, load_key
from dialog import OrderSession, pick_lang
from nlu import fold, parse_order

APP = Path(__file__).resolve().parent
DATA = Path(os.environ.get("VOICE_INPUT_DATA", Path.home() / "voice-input"))
NEW_CUSTOMER = 120                                          # seconds of silence after which the order starts again


def load_menu():
    return json.loads((APP / "menu.json").read_text(encoding="utf-8"))


def choose_engine(wanted="auto"):
    """auto: the cloud service when an API key is saved, otherwise offline."""
    if wanted != "auto":
        return wanted
    try:
        load_key()
        return "cloud"
    except CloudError:
        return "offline"


def normalise(x, target_dbfs=-20.0):
    """Brings a sentence to normal speech level without clipping."""
    rms, peak = np.sqrt(np.mean(x ** 2)) + 1e-9, np.abs(x).max() + 1e-9
    return (x * min(10 ** (target_dbfs / 20) / rms, 0.99 / peak)).astype(np.float32)


class Assistant:
    """engine: "cloud" or "offline". mute: do not play the replies. log: also keep the text of everything heard."""

    def __init__(self, engine="offline", model="medium", mute=False, log=False):
        self.engine, self.mute, self.log, self.menu = engine, mute, log, load_menu()
        self.session, self.last, self.lock = OrderSession(self.menu), 0.0, threading.Lock()
        if engine == "cloud":
            self.cloud = Sarvam(menu=self.menu)
        else:
            from offline_speech import OfflineSpeech
            self.offline = OfflineSpeech(self.menu, model)

    def hear(self, x, order=True):
        """-> text, language code, sure, text without menu hints"""
        x = normalise(x)
        if self.engine == "cloud":
            text, code, _ = self.cloud.stt((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
            return text, (code or "")[:2], True, text
        if not order:
            text = self.offline.recognise(x, hints=False)
            return text, "en", True, text
        text = self.offline.recognise(x)
        items = sorted(i["item"] for i in parse_order(text, self.menu)[0])
        if not items:
            return text, "en", True, text
        # Listen again without the menu hints. If that gives neither the same items nor similar words, the hints may
        # have turned something else into a menu item, so the customer is asked first.
        from rapidfuzz import fuzz
        plain = self.offline.recognise(x, hints=False)
        sure = (items == sorted(i["item"] for i in parse_order(plain, self.menu)[0])
                or fuzz.ratio(fold(text), fold(plain)) >= 60)
        return text, "en", sure, plain

    def compare(self, takes, order=True):
        """Recognises one sentence as several microphones heard it and returns the most believable version: what most
        microphones agree on, then a confirmed order, then the microphone that heard the customer best."""
        heard = []
        for t in takes:
            t.update(heard="", lang="", sure=True, plain="", used=False)
            if t["ok"]:
                t["heard"], t["lang"], t["sure"], t["plain"] = self.hear(t["x"], order)
                items = parse_order(t["heard"], self.menu)[0] if order else []
                t["key"] = str(sorted((i["item"], str(i["qty"]), str(i["variant"])) for i in items)) if items else fold(t["heard"])
                t["order"] = bool(items) and t["sure"]
                if t["heard"]:
                    heard.append(t)
        if not heard:
            return {"heard": "", "lang": "", "sure": True, "plain": "", "mic": ""}
        votes = {t["key"]: sum(o["key"] == t["key"] for o in heard) for t in heard}
        best = max(heard, key=lambda t: (votes[t["key"]], t["order"], t["db"]))
        for t in heard:
            t["used"] = t["key"] == best["key"]
        return dict(best, sure=any(t["sure"] for t in heard if t["used"]))

    def turn(self, x, mic="", order=True, info=None, test=False):
        """Handles one sentence and returns what happened. order=False only writes down what was heard.
        test=True recognises it exactly as an order, but does not answer or save anything.
        x: its sound, or the result of listener.Group with a "mic" name in every entry.
        self.emit(event) is called before the reply is spoken."""
        with self.lock:
            t0 = time.time()
            if t0 - self.last > NEW_CUSTOMER:
                self.session = OrderSession(self.menu)
            s = self.session
            ev = dict(info or {}, time=datetime.datetime.now().strftime("%H:%M:%S"), mic=mic, mode="test" if test else "order" if order else "listen",
                      heard="", plain="", lang="", reply=None, sure=True, final=None, error=None)
            try:
                if isinstance(x, list):
                    best = self.compare(x, order or test)
                    ev.update({k: best[k] for k in ("heard", "lang", "sure", "plain", "mic")})
                    ev["mics"] = [{k: t[k] for k in ("mic", "heard", "db", "ok", "used")} for t in x]
                else:
                    ev["heard"], ev["lang"], ev["sure"], ev["plain"] = self.hear(x, order)
            except CloudError as e:
                ev["error"] = str(e)
            ev["secs"] = round(time.time() - t0, 2)
            if order and not test and not ev["error"]:
                ev["reply"] = s.handle(ev["heard"], pick_lang(ev["heard"], ev["lang"], s), ev["sure"])
                if ev["reply"]:
                    self.last = time.time()
                if s.final:
                    ev["final"] = [{k: i[k] for k in ("item", "qty", "variant")} for i in s.final]
                    self._write("orders.jsonl", {"time": datetime.datetime.now().isoformat(timespec="seconds"),
                                                 "mic": mic, "language": s.lang, "order": ev["final"]})
            ev["cart"] = [s.phrase(i) for i in s.cart]
            if self.log:
                self._write("heard.jsonl", {"date": datetime.date.today().isoformat(), **{k: v for k, v in ev.items() if k != "clips"}})
            self.emit(ev)
            if ev["reply"] and not self.mute:
                try:
                    self.say(ev["reply"], s.lang)
                except (CloudError, FileNotFoundError) as e:
                    self.emit(dict(ev, heard="", reply=None, final=None, error=str(e)))
            return ev

    def clear(self):
        """Forgets the current order."""
        self.session = OrderSession(self.menu)

    @staticmethod
    def _write(name, row):
        DATA.mkdir(parents=True, exist_ok=True)
        with (DATA / name).open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    @staticmethod
    def emit(ev):
        if ev["error"]:
            print(f"\n!! {ev['error']}", flush=True)
            return
        extra = "" if fold(ev["plain"]) == fold(ev["heard"]) else f"\n        (without menu hints: {ev['plain'] or 'nothing'})"
        print(f"\nHEARD : {ev['heard'] or '(nothing)'}   [{ev['lang'] or '?'}, {ev['secs']} s]{extra}", flush=True)
        for m in ev.get("mics", []):
            print(f"  {'*' if m['used'] else ' '} {m['mic']:<12} {m['db']:5.1f} dB  {m['heard'] or ('(nothing)' if m['ok'] else '(too quiet here)')}", flush=True)
        if ev["mode"] == "order":
            print(f"REPLY : {ev['reply'] or '(not an order, staying silent)'}", flush=True)
        if ev["final"]:
            print("ORDER SAVED:", ev["final"], flush=True)

    def say(self, text, lang):
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            if self.engine == "cloud":
                Path(path).write_bytes(self.cloud.tts(text, lang))
            else:
                self.offline.say(text, path)
            play_file(path)
        finally:
            os.unlink(path)
