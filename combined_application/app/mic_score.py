"""Microphone test: a person reads known sentences aloud, and every microphone is marked correct or wrong.

The sentences are in test_sentences.txt, one per line. A sentence that names menu items is correct when item, quantity
and choice are all right. Any other sentence is correct when all its words are right.
"""
import csv
import datetime
from pathlib import Path

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

from nlu import NUM, fold, parse_order

SENTENCES = Path(__file__).resolve().parent / "test_sentences.txt"
CORRECT, WRONG, SILENT = "correct", "wrong", "not heard"
ALIKE = 55                                                  # below this, what was heard was not the sentence (0..100)


def words(text):
    """Comparable words: no capitals or punctuation, "two" = "2"."""
    return [str(NUM.get(w, w)) if w not in ("a", "an") else w for w in fold(text).split()]


def words_right(said, heard):
    """Share of the words that arrived, 0..1. Missing, wrong and extra words all count."""
    a, b = words(said), words(heard)
    return max(0.0, 1 - Levenshtein.distance(a, b) / len(a)) if a else 0.0


class MicScore:
    def __init__(self, menu, folder, sentences=None):
        self.menu, self.folder = menu, Path(folder)
        self.sentences = sentences or [s.strip() for s in SENTENCES.read_text(encoding="utf-8").splitlines() if s.strip()]
        self.new()

    def new(self):
        """Starts an empty test with a new result file."""
        self.at, self.rounds, self.ignored = 0, [], None
        self.file = self.folder / f"mic_test_{datetime.datetime.now():%Y-%m-%d_%H-%M-%S}.csv"

    @property
    def sentence(self):
        return self.sentences[self.at % len(self.sentences)]

    def _order(self, text):
        return sorted(((i["item"], i["qty"], i["variant"]) for i in parse_order(text, self.menu)[0]), key=str)

    def is_correct(self, heard, said=None):
        said = said or self.sentence
        want = self._order(said)
        return self._order(heard) == want if want else words(heard) == words(said)

    def judge(self, mics, note=""):
        """mics: [{"mic", "heard", "db", "ok"}], the same moment at every microphone. Adds "mark" to each and goes on to
        the next sentence. Returns False, without counting, if no microphone heard anything like the sentence: that was
        somebody else talking, or nobody understood it, which only the person reading can tell (see missed())."""
        for m in mics:
            m["mark"] = SILENT if not m["heard"] else CORRECT if self.is_correct(m["heard"]) else WRONG
        if self.rounds and not any(m["mark"] == CORRECT for m in mics) and self.rounds[-1]["said"] != self.sentence \
                and any(m["heard"] and self.is_correct(m["heard"], self.rounds[-1]["said"]) for m in mics):
            return False                                    # the previous sentence again: it already has its result
        said = " ".join(words(self.sentence))
        if not any(m["mark"] == CORRECT or fuzz.ratio(said, " ".join(words(m["heard"]))) >= ALIKE for m in mics if m["heard"]):
            self.ignored = mics, note
            return False
        self._count(mics, note)
        return True

    def missed(self, names, note=""):
        """The sentence was said, but judge() did not count it or no microphone noticed it."""
        mics, note = self.ignored or ([{"mic": n, "heard": "", "db": 0.0, "ok": False, "mark": SILENT} for n in names], note)
        self._count(mics, note)

    def _count(self, mics, note):
        self.rounds.append({"time": datetime.datetime.now().strftime("%H:%M:%S"), "at": self.at, "said": self.sentence, "note": note,
                            "mics": [dict(m, words=words_right(self.sentence, m["heard"])) for m in mics]})
        self.skip()
        self.save()

    def skip(self):
        self.at, self.ignored = self.at + 1, None

    def undo(self):
        """Removes the last result and asks for that sentence again."""
        if self.rounds:
            self.at, self.ignored = self.rounds.pop()["at"], None
            self.save()

    def table(self):
        """-> {microphone: {"n", "correct", "wrong", "not heard", "words" (0..1), "db" (None = never loud enough), "last"}}"""
        out = {}
        for m in (m for r in self.rounds for m in r["mics"]):
            t = out.setdefault(m["mic"], {"n": 0, CORRECT: 0, WRONG: 0, SILENT: 0, "words": [], "db": [], "last": ""})
            t["n"] += 1
            t[m["mark"]] += 1
            t["words"].append(m["words"])
            t["last"] = m["mark"]
            if m["ok"]:
                t["db"].append(m["db"])
        for t in out.values():
            t["words"] = sum(t["words"]) / t["n"]
            t["db"] = sum(t["db"]) / len(t["db"]) if t["db"] else None
        return out

    def save(self):
        """Every result in one table that a spreadsheet can open. Written again after each sentence."""
        self.folder.mkdir(parents=True, exist_ok=True)
        with self.file.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["time", "number", "sentence said", "microphone", "result", "heard", "words right %", "voice above room dB", "filter"])
            for k, r in enumerate(self.rounds, 1):
                for m in r["mics"]:
                    w.writerow([r["time"], k, r["said"], m["mic"], m["mark"], m["heard"], round(100 * m["words"]), m["db"] if m["ok"] else "", r["note"]])
