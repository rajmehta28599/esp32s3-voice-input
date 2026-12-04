"""Order conversations in three languages. No audio, no network, no models."""
import pytest

from assistant import load_menu
from dialog import OrderSession, pick_lang
from nlu import find_variant, fold, parse_order
from orders import ORDERS

MENU = load_menu()
ROTI2B, NAAN1P = ("roti", 2, "butter"), ("naan", 1, "plain")


def key(items):
    return [(i["item"], i["qty"], i["variant"]) for i in items]


@pytest.mark.parametrize("lang, lines, order", [
    ("en", ["two roti", "with butter", "one naan plain", "that's all"], [ROTI2B, NAAN1P]),
    ("en", ["3 roti and 1 lassi", "blah", "oil", "sweet please", "no", "two chai", "yes"],
     [("roti", 3, "oil"), ("lassi", 1, "sweet"), ("chai", 2, None)]),
    ("en", ["pre roti", "three", "butter", "yes"], [("roti", 3, "butter")]),
    ("en", ["two roti", "cancel"], None),
    ("hi", ["मुझे दो रोटी चाहिए", "मक्खन वाली", "एक मीठी लस्सी भी", "बस इतना ही"], [ROTI2B, ("lassi", 1, "sweet")]),
    ("hi", ["भैया तीन बटर नान और दो चाय बिना चीनी देना", "हाँ"], [("naan", 3, "butter"), ("chai", 2, "no sugar")]),
    ("hi", ["रोटी दो", "सादी", "नहीं", "एक दाल", "जी"], [("roti", 1, "plain"), ("dal tadka", 1, None)]),
    ("gu", ["મને બે રોટલી આપો", "માખણવાળી", "એક ખારી લસ્સી", "બસ આટલું જ"], [ROTI2B, ("lassi", 1, "salty")]),
    ("gu", ["ત્રણ તેલવાળી રોટલી અને બે ચા ખાંડ વગર", "હા"], [("roti", 3, "oil"), ("chai", 2, "no sugar")]),
    ("gu", ["એક પનીર બટર મસાલા", "ઓછું તીખું", "ના", "ચાર નાન", "લસણ", "હા"], [("paneer butter masala", 1, "mild"), ("naan", 4, "garlic")]),
])
def test_conversation(lang, lines, order):
    s = OrderSession(MENU)
    for line in lines:
        s.handle(line, lang)
    assert (key(s.final) if s.final else None) == order


@pytest.mark.parametrize("text, order", [
    ('two roti, one naan', [('roti', 2, None), ('naan', 1, None)]),
    ('2 butter roti और 1 sweet lassi', [ROTI2B, ('lassi', 1, 'sweet')]),
    ('do roti', [('roti', 2, None)]),
    ('teen butter naan', [('naan', 3, 'butter')]),
    ('what do you have', []),
    ('दो रोटी मक्खन के साथ, एक गार्लिक नान', [ROTI2B, ('naan', 1, 'garlic')]),
    ('two roti with butter one lassi salty', [ROTI2B, ('lassi', 1, 'salty')]),
    ('one roti with oil garlic naan', [('roti', 1, 'oil'), ('naan', 1, 'garlic')]),
    ('for roti with oil', [('roti', 4, 'oil')]),
    ('to garlic naan', [('naan', 2, 'garlic')]),
    ('i want roti with butter', [('roti', 1, 'butter')]),
    ('५ चाय', [('chai', 5, None)]),
    ('એક પ્લેટ પનીર તીખું', [('paneer butter masala', 1, 'spicy')]),
    ("tea, chai.", [("chai", 1, None)]),
])
def test_one_sentence(text, order):
    assert key(parse_order(text, MENU)[0]) == order


@pytest.mark.parametrize("text, order", ORDERS)
def test_benchmark_orders(text, order):
    assert sorted(key(parse_order(text, MENU)[0]), key=str) == sorted(order, key=str)


def test_silent_when_it_is_not_an_order():
    s = OrderSession(MENU)
    for noise in ("Thank you for watching!", "what time is the meeting", "yes", "cancel", "", "नमस्ते आप कैसे हैं",
                  "કેમ છો મજામાં", "मुझे कल छुट्टी चाहिए", "yesterday we all went out and had a really nice pizza together"):
        assert s.handle(noise, "en") is None, noise


def test_asks_again_only_once():
    s = OrderSession(MENU)
    assert s.handle("two roti") and s.handle("hmm what") and s.handle("see you tomorrow") is None
    assert s.handle("butter").startswith("I have two roti with butter")


def test_reply_language_follows_the_customer():
    s = OrderSession(MENU)
    assert pick_lang("મને બે રોટલી આપો", "gu", s) == "gu" and s.handle("મને બે રોટલી આપો", "gu")
    assert pick_lang("butter", "en", s) == "gu"             # one word does not switch the language
    assert pick_lang("दो रोटी", "gu", s) == "hi"
    assert pick_lang("I want two roti with butter", "en", s) == "en"


def test_asks_when_unsure():
    s = OrderSession(MENU)
    assert s.handle("paneer butter masala", "en", sure=False) == "Did you say one paneer butter masala?" and not s.cart
    assert s.handle("no", "en") == "Sorry. Please tell me again, what would you like?" and not s.cart
    assert s.handle("one buttermilk", "en") == "I have one buttermilk. Is that all?"
    assert s.handle("two roti", "en", sure=False)
    assert s.handle("yes") == "Two roti. Would you like butter, oil or plain?"


def test_says_when_a_dish_is_not_on_the_menu():
    s = OrderSession(MENU)
    assert s.handle("one pizza please", "en").strip() == "Sorry, we do not have pizza." and not s.cart
    assert s.handle("एक डोसा देना", "hi").strip() == "माफ़ कीजिए, डोसा हमारे पास नहीं है।"
    assert s.handle("બે છાશ", "gu") == "તમારો ઓર્ડર છે, બે છાશ. બસ આટલું જ?"
    assert s.handle("one palak paneer and one chai", "en").startswith("Sorry, we do not have palak paneer. I have two buttermilk, one chai.")


def test_every_choice_the_system_says_is_also_understood():
    for item, spec in MENU["items"].items():
        for lang in ("en", "hi", "gu"):
            if lang != "en":
                assert key(parse_order(spec["say"][lang], MENU)[0])[0][0] == item
            for v in spec["variants"]:
                assert find_variant(item, fold(MENU["variant_say"][v][lang]), MENU) == v
