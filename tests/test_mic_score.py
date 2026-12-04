"""Scoring of the microphone test. No audio."""
import csv

import pytest

from assistant import load_menu
from mic_score import CORRECT, SILENT, WRONG, MicScore, words_right
from orders import ORDERS

MENU = load_menu()


def mics(*heard):
    return [{"mic": f"M{i}", "heard": h, "db": 12.0 if h else 0.0, "ok": bool(h)} for i, h in enumerate(heard)]


@pytest.fixture
def score(tmp_path):
    return MicScore(MENU, tmp_path)


def test_sentences_are_the_benchmark_orders(score):
    assert score.sentences == [s for s, _ in ORDERS]
    assert [score._order(s) for s, _ in ORDERS] == [sorted(w, key=str) for _, w in ORDERS]


def test_each_microphone_gets_its_own_mark_and_the_next_sentence_follows(score):
    m = mics("2 Roti with butter.", "two roti", "")
    assert score.judge(m) and [x["mark"] for x in m] == [CORRECT, WRONG, SILENT]
    assert score.sentence == ORDERS[1][0]
    assert {k: t[CORRECT] for k, t in score.table().items()} == {"M0": 1, "M1": 0, "M2": 0}


def test_other_people_talking_is_not_counted(score):
    for text in ("I don't know, I don't know, I don't know.", "did you see the match yesterday", "Thank you."):
        assert not score.judge(mics(text, "", ""))
    assert score.at == 0 and not score.rounds


def test_a_sentence_nobody_understood_can_be_counted(score):
    score.judge(mics("did you see it", "", ""))
    score.missed(["M0", "M1", "M2"])
    assert [m["mark"] for m in score.rounds[0]["mics"]] == [WRONG, SILENT, SILENT]
    score.missed(["M0", "M1", "M2"])                        # nothing was heard at all this time
    assert [m["mark"] for m in score.rounds[1]["mics"]] == [SILENT] * 3 and score.at == 2


def test_the_previous_sentence_is_not_scored_against_the_next(score):
    score.at = 4
    score.missed(["M0", "M1"])
    m = mics("one chai with sugar", "one chai with sugar")
    assert score.sentence == "two chai no sugar" and not score.judge(m)
    assert len(score.rounds) == 1 and score.at == 5


def test_undo_asks_again_and_removes_the_result_from_the_file(score):
    score.skip()
    score.judge(mics("one naan with garlic"))
    score.judge(mics("three roti"))
    score.undo()
    assert score.sentence == "three roti" and len(score.rounds) == 1
    rows = list(csv.reader(score.file.open(encoding="utf-8-sig")))
    assert len(rows) == 2 and rows[1][2:6] == ["one naan with garlic", "M0", "correct", "one naan with garlic"]


def test_a_sentence_without_menu_items_needs_all_words(tmp_path):
    s = MicScore(MENU, tmp_path, ["please open the door"])
    m = mics("Please open the door!", "please open a door")
    assert s.judge(m) and [x["mark"] for x in m] == [CORRECT, WRONG]


def test_words_right():
    assert words_right("two roti with butter", "2 roti, with butter") == 1
    assert words_right("two roti with butter", "two roti") == 0.5
    assert words_right("two roti", "") == 0
