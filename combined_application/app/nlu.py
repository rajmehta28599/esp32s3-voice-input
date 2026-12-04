"""Finds items, quantities and choices in English, Hindi, Gujarati or mixed speech.

Gujarati script is folded onto Devanagari and spelling variants are merged, so one word list serves both.
"""
import re
import unicodedata
from rapidfuzz import fuzz

NUMBERS = {1: "one a an single ek एक એક", 2: "two double दो બે", 3: "three teen tran तीन ત્રણ", 4: "four char chaar चार ચાર",
           5: "five panch paanch पांच पाँच પાંચ પાંચ", 6: "six छह छः छे छ છ", 7: "seven सात સાત", 8: "eight आठ આઠ",
           9: "nine नौ નવ", 10: "ten दस દસ"}
# misheard numbers, trusted only directly before an item ("for roti" = four roti)
SOUNDS_LIKE = {"won": 1, "to": 2, "too": 2, "tree": 3, "free": 3, "for": 4, "fore": 4, "ate": 8,
               "do": 2, "be": 2}                             # Hindi / Gujarati two in Latin letters
FILLER = """please want me some get i would like give the of with have can add order need also plus we us take make more
 and it is ok okay yes yeah hi hello so just then you bring plate plates cup cups glass piece pieces no not
 मुझे मुझको हमें हमको मेरे हमारे लिए के की का को भाई भैया जी हां हाँ ठीक है बस चाहिए दीजिए दे देना और भी साथ कृपया प्लीज एवं
 प्लेट कप गिलास ग्लास पीस वाली वाला वाले लाओ लाइए ऑर्डर अच्छा फिर
 મને અમને મારે અમારે માટે ભાઈ પ્લીઝ જોઈએ છે આપો આપજો હા સારું બસ અને પણ સાથે વાળી વાળું વાળા લાવો પ્લેટ કપ ગ્લાસ નંગ ઓર્ડર એની ની નું ના"""
JOIN = "and also plus और एवं तथा साथ अने અને તથા"
WITH = "with के साथ સાથે"


def fold(text):
    """Lower case, no punctuation, Gujarati -> Devanagari letters, long/short vowels and nasal marks merged."""
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(chr(ord(c) - 0x180) if 0x0A80 <= ord(c) <= 0x0AFF else c for c in t)
    t = t.translate({0x093C: None, 0x0901: 0x0902, 0x0940: 0x093F, 0x0942: 0x0941, 0x0908: 0x0907, 0x090A: 0x0909,
                     0x0949: 0x093E, 0x0911: 0x0906, 0x0945: 0x0947, 0x200D: None, 0x200C: None, 0x0964: 0x20,
                     **{0x0966 + i: 0x30 + i for i in range(10)}})
    t = re.sub(r"[^a-z0-9ऀ-ॣ ]+", " ", t.replace("ः", ""))
    return " ".join(t.split())


NUM = {fold(w): n for n, ws in NUMBERS.items() for w in ws.split()}
FILL = {fold(w) for w in FILLER.split()}
JOINS = {fold(w) for w in JOIN.split()}
WITHS = {fold(w) for w in WITH.split()}


# common dishes, English / Hindi / Gujarati. Ones that are not in menu.json get "Sorry, we do not have ..."
FOODS = [f.split("/") for f in """pizza/पिज़्ज़ा/પિઝા;burger/बर्गर/બર્ગર;coffee/कॉफ़ी/કોફી;masala dosa/मसाला डोसा/મસાલા ઢોસા;dosa/डोसा/ઢોસા
idli/इडली/ઇડલી;biryani/बिरयानी/બિરયાની;fried rice/फ्राइड राइस/ફ્રાઇડ રાઇસ;rice/चावल/ભાત;samosa/समोसा/સમોસા;sandwich/सैंडविच/સેન્ડવિચ
vada pav/वड़ा पाव/વડાપાવ;pav bhaji/पाव भाजी/પાવભાજી;thali/थाली/થાળી;paratha/पराठा/પરોઠા;puri/पूरी/પૂરી;raita/रायता/રાયતું;papad/पापड़/પાપડ
salad/सलाद/સલાડ;ice cream/आइसक्रीम/આઇસક્રીમ;gulab jamun/गुलाब जामुन/ગુલાબ જાંબુ;kulfi/कुल्फी/કુલ્ફી;momos/मोमोज/મોમોસ;noodles/नूडल्स/નૂડલ્સ
manchurian/मंचूरियन/મંચુરિયન;soup/सूप/સૂપ;pasta/पास्ता/પાસ્તા;maggi/मैगी/મેગી;khichdi/खिचड़ी/ખીચડી;dhokla/ढोकला/ઢોકળા;thepla/थेपला/થેપલા
chole bhature/छोले भटूरे/છોલે ભટૂરે;chole/छोले/છોલે;rajma/राजमा/રાજમા;kofta/कोफ्ता/કોફ્તા;milkshake/मिल्कशेक/મિલ્કશેક;juice/जूस/જ્યુસ;coke/कोक/કોક
pepsi/पेप्सी/પેપ્સી;soda/सोडा/સોડા;chicken/चिकन/ચિકન;mutton/मटन/મટન;egg/अंडा/ઈંડા;palak paneer/पालक पनीर/પાલક પનીર;kadai paneer/कड़ाही पनीर/કડાઈ પનીર
paneer tikka/पनीर टिक्का/પનીર ટિક્કા;kulcha/कुलचा/કુલચા;jalebi/जलेबी/જલેબી""".replace("\n", ";").split(";")]


def number(tok):
    if tok.isdigit():
        return int(tok) if 0 < int(tok) <= 99 else None
    return NUM.get(tok)


def has(text, phrase):
    return f" {phrase} " in f" {text} "


_cache = {}


def other_food(text, menu):
    """A well-known dish that is not on the menu -> {"en":..., "hi":..., "gu":...} or None. text is folded."""
    have = {" ".join(a) for a, _ in _compiled(menu)[0]}
    for f in sorted(FOODS, key=lambda f: -len(f[0])):
        if not any(fold(w) in have for w in f) and any(has(text, fold(w)) for w in f):
            return dict(zip(("en", "hi", "gu"), f))
    return None


def _compiled(menu):
    if id(menu) not in _cache:
        items = sorted(((fold(a).split(), n) for n, s in menu["items"].items() for a in s["aliases"]),
                       key=lambda x: -len(x[0]))
        var = {n: sorted(((fold(a), v) for v, al in s["variants"].items() for a in al), key=lambda x: -len(x[0]))
               for n, s in menu["items"].items()}
        words = {w for vs in var.values() for a, _ in vs for w in a.split()}
        _cache[id(menu)] = (menu, items, var, words)
    return _cache[id(menu)][1:]


def find_variant(item, text, menu):
    """text must be folded. The longest match wins ('no sugar' before 'sugar')."""
    return next((v for a, v in _compiled(menu)[1][item] if has(text, a)), None)


def find_number(text):
    return next((n for t in text.split() if (n := number(t) or SOUNDS_LIKE.get(t))), None)


def _mentions(toks, menu):
    """[(start, end, item)] of every menu item named, longest names first, then near-misses like 'roty'."""
    items, _, vwords = _compiled(menu)
    used, out = [False] * len(toks), []
    have = {" ".join(a) for a, _ in items}
    for w in (fold(x) for f in FOODS for x in f):
        if " " in w and w not in have:
            n = len(w.split())
            for i in range(len(toks) - n + 1):
                if toks[i:i + n] == w.split():
                    used[i:i + n] = [True] * n
    for alias, name in items:
        for i in range(len(toks) - len(alias) + 1):
            if toks[i:i + len(alias)] == alias and not any(used[i:i + len(alias)]):
                out.append((i, i + len(alias), name))
                used[i:i + len(alias)] = [True] * len(alias)
    for i, t in enumerate(toks):
        if used[i] or len(t) < 3 or number(t) or t in FILL or t in vwords or t in JOINS or t in SOUNDS_LIKE:
            continue
        best = max(((fuzz.ratio(t, a[0]), n) for a, n in items if len(a) == 1 and len(a[0]) >= 3), default=(0, None))
        if best[0] >= 82:
            out.append((i, i + 1, best[1]))
            used[i] = True
    out.sort()
    # "tea, chai" is one tea said twice, not two items
    return [m for k, m in enumerate(out) if not (k and m[2] == out[k - 1][2] and m[0] == out[k - 1][1])]


def parse_order(text, menu):
    """-> (items, unknown). Each item: item, qty, qty_sure, variant, ask (choices still to be asked)."""
    toks = fold(text).split()
    items, var, vwords = _compiled(menu)
    found = _mentions(toks, menu)
    if not found:
        return [], [" ".join(toks)] if toks else []
    # where does the next item's description start? at its number, else at a joining word, else at its adjectives
    bounds = [0]
    for (_, e, _), (s, _, _) in zip(found, found[1:]):
        gap = range(e, s)
        cut = next((i for i in gap if number(toks[i])), None)
        if cut is None:
            cut = next((i for i in gap if toks[i] in JOINS and toks[i] not in WITHS), None)
        if cut is None:
            # "with oil | garlic naan": the first choice after "with" belongs to the earlier item
            low = max((i + 2 for i in gap if toks[i] == "with"), default=e)
            cut = s
            while cut > low and toks[cut - 1] in vwords:
                cut -= 1
        bounds.append(cut)
    bounds.append(len(toks))

    out = []
    for k, (s, e, name) in enumerate(found):
        before, after = toks[bounds[k]:s], toks[e:bounds[k + 1]]
        qty, sure = next((n for t in reversed(before) if (n := number(t))), None), True
        if qty is None:
            near = [t for t in before if t not in vwords]
            if near and near[-1] in SOUNDS_LIKE:
                qty = SOUNDS_LIKE[near[-1]]
            elif near and near[-1] not in FILL and near[-1] not in JOINS:
                qty, sure = 1, False                        # an unknown word where a number belongs: ask
            elif after and number(after[0]) and after[0] != fold("दो"):
                qty = number(after[0])                      # "रोटी चार"; but "रोटी दो" means "give me roti"
            else:
                qty = 1
        spec = menu["items"][name]
        v = find_variant(name, " ".join(before + ["|"] + after), menu)
        ask = list(spec["variants"]) if spec.get("ask_variant") and v is None else []
        out.append({"item": name, "qty": qty, "qty_sure": sure, "variant": v, "ask": ask})
    return out, []
