"""Order conversation in English, Hindi and Gujarati: adds items, asks for a missing choice, confirms.
The reply is in the language the customer used."""
from nlu import FILL, fold, has, parse_order, find_variant, find_number, number, other_food

NUMS = {"en": "zero one two three four five six seven eight nine ten".split(),
        "hi": "शून्य एक दो तीन चार पांच छह सात आठ नौ दस".split(),
        "gu": "શૂન્ય એક બે ત્રણ ચાર પાંચ છ સાત આઠ નવ દસ".split()}
T = {
    "en": dict(ask="{it}. Would you like {opts}?", more="I have {cart}. Is that all?", many="How many {it}?",
               final="Thank you. Your order is {cart}.", cancel="Okay, order cancelled. What would you like?",
               sorry="Sorry, I did not catch that.", what="What else would you like?", oor=" or ",
               did="Did you say {cart}?", again="Sorry. Please tell me again, what would you like?", none="Sorry, we do not have {x}."),
    "hi": dict(ask="{it}। {opts}, कौन सी चाहिए?", more="आपका ऑर्डर है, {cart}। बस इतना ही?", many="{it} की संख्या बताइए।",
               final="धन्यवाद। आपका ऑर्डर है, {cart}।", cancel="ठीक है, ऑर्डर रद्द कर दिया। आप क्या लेंगे?",
               sorry="माफ़ कीजिए, समझ नहीं आया।", what="और क्या चाहिए?", oor=" या ",
               did="क्या आपने कहा, {cart}?", again="माफ़ कीजिए। फिर से बताइए, क्या चाहिए?", none="माफ़ कीजिए, {x} हमारे पास नहीं है।"),
    "gu": dict(ask="{it}. {opts}, કઈ જોઈએ?", more="તમારો ઓર્ડર છે, {cart}. બસ આટલું જ?", many="{it}ની સંખ્યા કહો.",
               final="આભાર. તમારો ઓર્ડર છે, {cart}.", cancel="સારું, ઓર્ડર રદ કર્યો. તમને શું જોઈએ?",
               sorry="માફ કરશો, સમજાયું નહીં.", what="બીજું શું જોઈએ?", oor=" કે ",
               did="શું તમે કહ્યું, {cart}?", again="માફ કરશો. ફરીથી કહો, શું જોઈએ?", none="માફ કરશો, {x} અમારી પાસે નથી."),
}
DONE = [fold(x) for x in ("that s all", "thats all", "that is all", "that will be all", "nothing else", "nothing more", "done",
        "confirm", "no thanks", "no thank you", "place the order", "बस", "इतना ही", "हो गया", "कुछ नहीं", "और कुछ नहीं", "कन्फर्म",
        "બસ", "આટલું જ", "થઈ ગયું", "કંઈ નહીં", "બીજું કંઈ નહીં", "કન્ફર્મ")]
YES = [fold(x) for x in ("yes", "yeah", "yep", "correct", "right", "ok", "okay", "हां", "जी", "सही है", "ठीक है", "हा", "હા", "બરાબર", "સાચું", "ઓકે", "ओके")]
NO = [fold(x) for x in ("no", "nope", "not yet", "नहीं", "ना", "ના", "નહીં", "નહિ")]
CANCEL = [fold(x) for x in ("cancel", "start over", "रद्द", "कैंसल", "कैंसिल", "રદ", "કેન્સલ")]
BEFORE = {"plain", "mild", "spicy", "sweet", "salty"}      # English: "one plain naan", but "two roti with butter"


def pick_lang(text, code, session):
    """Reply language: the script of what was said, else what the recogniser detected. One-word answers such as
    "butter" do not switch a Hindi or Gujarati conversation to English."""
    if any("\u0a80" <= c <= "\u0aff" for c in text):
        return "gu"
    if any("\u0900" <= c <= "\u097f" for c in text):
        return "hi"
    if session.cart and session.lang != "en" and len(text.split()) <= 3:
        return session.lang
    return code if code in T else "en"


def hit(text, phrases):
    return any(has(text, p) for p in phrases)


class OrderSession:
    def __init__(self, menu):
        self.menu, self.cart, self.final, self.lang = menu, [], None, "en"
        self.guess = None                                   # items we are not sure we heard

    # ---- wording
    def _num(self, n):
        w = NUMS[self.lang]
        return w[n] if n < len(w) else str(n)

    def _item(self, name):
        return self.menu["items"][name].get("say", {}).get(self.lang, name)

    def _var(self, v):
        return self.menu.get("variant_say", {}).get(v, {}).get(self.lang, v)

    def phrase(self, it):
        n, name, v = self._num(it["qty"]), self._item(it["item"]), it["variant"]
        if not v:
            return f"{n} {name}"
        if self.lang == "en" and v not in BEFORE:
            return f"{n} {name} with {v}"
        return f"{n} {self._var(v)} {name}"

    def _t(self, key, **k):
        return T[self.lang][key].format(**k)

    def _cart(self, items):
        return ", ".join(self.phrase(i) for i in items)

    # ---- logic
    def _pending(self):
        return next((it for it in self.cart if it["ask"] or not it["qty_sure"]), None)

    def _next(self):
        p = self._pending()
        if p and not p["qty_sure"]:
            return self._t("many", it=self._item(p["item"]))
        if p:
            o = [self._var(v) for v in self.menu["items"][p["item"]]["variants"]]
            opts = o[0] if len(o) == 1 else ", ".join(o[:-1]) + T[self.lang]["oor"] + o[-1]
            s = self._t("ask", it=self.phrase(p), opts=opts)
            return s[0].upper() + s[1:]
        return self._t("more", cart=self._cart(self.cart))

    def handle(self, text, lang=None, sure=True):
        """Returns the reply to speak, or None to stay silent (always-on listening hears a lot that is
        not an order). self.final holds the order once the customer confirms it.
        sure=False: the recogniser may have bent the words towards the menu, so ask before accepting."""
        self.final = None
        t = fold(text)
        if not t:
            return None
        items, _ = parse_order(text, self.menu)
        food = other_food(t, self.menu)
        if food and not (items or self.cart or len([w for w in t.split() if w not in FILL and not number(w)]) <= 4):
            food = None                                         # people talking about food, not ordering
        if lang in T and (items or self.cart or self.guess or food):
            self.lang = lang
        if (self.cart or self.guess) and hit(t, CANCEL):
            self.cart, self.guess = [], None
            return self._t("cancel")
        if self.guess and not items:
            g, self.guess = self.guess, None
            if hit(t, YES) and not hit(t, NO):
                self.cart += g
                return self._next()
            return self._t("none", x=food[self.lang]) if food else self._t("again")
        self.guess = None
        sorry = self._t("none", x=food[self.lang]) + " " if food else ""
        if items and not sure:
            self.guess = items
            return sorry + self._t("did", cart=self._cart(items))
        p = self._pending()
        if food and not items:
            return sorry + (self._next() if self.cart else "")
        if p and (not items or (len(items) == 1 and items[0]["item"] == p["item"])):
            n, v = find_number(t), find_variant(p["item"], t, self.menu)
            if not p["qty_sure"] and n:
                p["qty"], p["qty_sure"] = n, True
                if v:
                    p["variant"], p["ask"] = v, []
                return self._next()
            if v and p["ask"]:
                p["variant"], p["ask"] = v, []
                return self._next()
            if p.get("reasked"):
                return None                                 # ask again only once; it may not be the customer
            p["reasked"] = True
            return self._t("sorry") + " " + self._next()
        if items:
            self.cart += items
            return sorry + self._next()
        if self.cart and not p:
            if hit(t, DONE) or (hit(t, YES) and not hit(t, NO)):
                self.final, self.cart = self.cart, []
                return self._t("final", cart=self._cart(self.final))
            if hit(t, NO) and len(t.split()) <= 4:
                return self._t("what")
        return None
