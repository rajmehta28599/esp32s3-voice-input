"""
Optional cloud speech for English, Hindi and Gujarati through Sarvam AI: speech to text and text to speech.
Docs: https://docs.sarvam.ai/api/speech-to-text/transcribe  and  .../text-to-speech/convert

The key is read from ~/.config/voice-input/.env (or the SARVAM_API_KEY environment variable), never from code.

  python cloud.py --setup     paste the key once (hidden); it is checked and saved privately
  python cloud.py --check     say and recognise one order in each language, with timing
"""
import base64
import getpass
import http.client
import io
import json
import os
import sys
import time
import urllib.parse
import uuid
import wave
from pathlib import Path

ENV = Path.home() / ".config" / "voice-input" / ".env"
BASE = os.environ.get("SARVAM_BASE_URL", "https://api.sarvam.ai")
STT_MODEL, TTS_MODEL, SPEAKER = "saaras:v4", "bulbul:v3", "priya"
TO_SARVAM = {"en": "en-IN", "hi": "hi-IN", "gu": "gu-IN"}
WHY = {"invalid_api_key_error": "The API key is wrong. Run: python cloud.py --setup",
       "insufficient_quota_error": "The Sarvam account has no credits left.",
       "rate_limit_exceeded_error": "Too many requests at once."}


class CloudError(Exception):
    pass


def load_key():
    if os.environ.get("SARVAM_API_KEY"):
        return os.environ["SARVAM_API_KEY"].strip()
    if ENV.exists():
        for line in ENV.read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() == "SARVAM_API_KEY" and v.strip():
                return v.strip().strip("\"'")
    raise CloudError("No API key yet. Get one at https://indus.sarvam.ai/key-management, then run: python cloud.py --setup")


class Sarvam:
    def __init__(self, key=None, menu=None):
        self.key = key or load_key()
        self.url = urllib.parse.urlsplit(BASE)
        self.conn, self.said = None, {}
        self.terms = self._keyterms(menu) if menu else []

    @staticmethod
    def _keyterms(menu):
        """Up to 50 menu words for the recogniser to listen for: names first, then choices."""
        out = []
        for n, s in menu["items"].items():
            out += [n, s.get("say", {}).get("hi"), s.get("say", {}).get("gu")]
        for v in menu.get("variant_say", {}).values():
            out += [v.get("en"), v.get("hi"), v.get("gu")]
        return [t for t in dict.fromkeys(out) if t and len(t) <= 64][:50]

    def _post(self, path, body, ctype):
        """Keeps the connection open between orders (saves a TLS handshake) and retries only what can recover."""
        err = None
        for wait in (0, 0.4, 1.2):
            time.sleep(wait)
            try:
                if self.conn is None:
                    C = http.client.HTTPSConnection if self.url.scheme == "https" else http.client.HTTPConnection
                    self.conn = C(self.url.netloc, timeout=15)
                self.conn.request("POST", path, body, {"api-subscription-key": self.key, "Content-Type": ctype})
                r = self.conn.getresponse()
                raw = r.read()
            except (OSError, http.client.HTTPException) as e:
                self.conn, err = None, CloudError(f"Cannot reach the speech service: {e!r}")
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                d = {}
            if r.status == 200:
                return d
            e = d.get("error") if isinstance(d.get("error"), dict) else {}
            err = CloudError(WHY.get(e.get("code")) or f"Speech service error {r.status}: {e.get('message') or raw[:200]!r}")
            if r.status not in (429, 500, 502, 503):
                break
        raise err

    def stt(self, pcm16, rate=16000):
        """int16 mono bytes -> (text, language code such as 'gu-IN', its probability or None)"""
        w = io.BytesIO()
        with wave.open(w, "wb") as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(rate); f.writeframes(pcm16)
        fields = {"model": STT_MODEL, "mode": "codemix", "language_code": "unknown"}
        if self.terms:
            fields["keyterms"] = json.dumps(self.terms, ensure_ascii=False)
        b = uuid.uuid4().hex
        body = b"".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items())
        body += (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="order.wav"\r\n'
                 f'Content-Type: audio/wav\r\n\r\n').encode() + w.getvalue() + f"\r\n--{b}--\r\n".encode()
        d = self._post("/speech-to-text", body, f"multipart/form-data; boundary={b}")
        return (d.get("transcript") or "").strip(), d.get("language_code"), d.get("language_probability")

    def tts(self, text, lang):
        """-> WAV bytes. Repeated sentences are kept, so they are not paid for or waited for twice."""
        k = (text, lang)
        if k not in self.said:
            d = self._post("/text-to-speech", json.dumps({"text": text, "language_code": TO_SARVAM.get(lang, "en-IN"),
                           "model": TTS_MODEL, "speaker": SPEAKER}).encode(), "application/json")
            if not d.get("audios"):
                raise CloudError("The speech service returned no audio.")
            if len(self.said) > 300:
                self.said.clear()
            self.said[k] = base64.b64decode(d["audios"][0])
        return self.said[k]


def save_key(key):
    """Checks the key with one tiny request, then saves it so only this user can read it."""
    key = key.strip()
    if not key:
        raise CloudError("No key was entered.")
    Sarvam(key).tts("ok", "en")
    ENV.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(ENV, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(f"SARVAM_API_KEY={key}\n")
    os.chmod(ENV, 0o600)


def setup():
    print("Create a key at https://indus.sarvam.ai/key-management and paste it here. It stays hidden.")
    save_key(getpass.getpass("API key: "))
    print("The key works and is saved in", ENV)


def check():
    from nlu import parse_order
    menu = json.loads((Path(__file__).parent / "menu.json").read_text(encoding="utf-8"))
    api = Sarvam(menu=menu)
    for lang, text in (("en", "two roti with butter and one sweet lassi"), ("hi", "दो बटर रोटी और एक मीठी लस्सी"),
                       ("gu", "બે બટર રોટલી અને એક મીઠી લસ્સી")):
        t0 = time.time(); wav = api.tts(text, lang); t1 = time.time()
        with wave.open(io.BytesIO(wav)) as f:
            rate, pcm = f.getframerate(), f.readframes(f.getnframes())
        heard, code, _ = api.stt(pcm, rate); t2 = time.time()
        got = [(i["item"], i["qty"], i["variant"]) for i in parse_order(heard, menu)[0]]
        ok = got == [("roti", 2, "butter"), ("lassi", 1, "sweet")]
        print(f"{lang}: {'OK   ' if ok else 'WRONG'} heard '{heard}' ({code})  speak {t1-t0:.1f} s, recognise {t2-t1:.1f} s  {got}")


if __name__ == "__main__":
    try:
        setup() if "--setup" in sys.argv else check() if "--check" in sys.argv else print(__doc__)
    except CloudError as e:
        sys.exit(str(e))
