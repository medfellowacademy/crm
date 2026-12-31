"""Record the sales contest voice (frontend/src/components/targets/contest/voice.js) with Kokoro, an
open-source voice (Apache 2.0) that runs on this computer. Nothing is sent anywhere.

  1. pip install kokoro-onnx soundfile, and put model.onnx + voices.bin (kokoro-onnx release
     "model-files-v1.0") in the working folder.
  2. node -e "import('./voice.mjs').then(v=>console.log(JSON.stringify(v.generalPhrases().map(t=>[v.code(t),t]))))" > general.json
     (voice.mjs is a copy of voice.js). For staff names use v.phrasesFor(name) in the same way.
  3. python make_voice.py general.json out_folder [part parts]

General phrases go to frontend/public/voice. Phrases with staff names are private: load them into the
contest_voice table, never into the repository. say.json {"Name": "phonemes"} fixes how a name is said.
"""
import json
import os
import re
import sys

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

VOICE, LANG, SPEED = os.environ.get("VOICE", "af_heart"), "en-us", 1.0


def tidy(a, rate):
    """Cut the silence at both ends and bring every phrase to the same loudness."""
    loud = np.flatnonzero(np.abs(a) > 0.012)
    if len(loud):
        a = a[max(0, loud[0] - int(rate * 0.02)):loud[-1] + int(rate * 0.06)]
    fade = int(rate * 0.012)
    a = a.copy()
    a[:fade] *= np.linspace(0, 1, fade)
    a[-fade:] *= np.linspace(1, 0, fade)
    voiced = a[np.abs(a) > 0.02]
    rms = float(np.sqrt(np.mean(voiced ** 2))) if len(voiced) else 1.0
    a = a * (0.17 / rms)
    return np.tanh(a * 1.05) * 0.95


def main():
    phrases = json.load(open(sys.argv[1], encoding="utf-8"))
    out = sys.argv[2]
    part, parts = (int(sys.argv[3]), int(sys.argv[4])) if len(sys.argv) > 4 else (0, 1)
    os.makedirs(out, exist_ok=True)
    say = {"lakhs": "lˈɑks", "lakh": "lˈɑk", "crore": "kɹˈɔɹ", "MedFellow": "mˈɛdfˌɛloʊ"}
    if os.path.exists("say.json"):
        say.update(json.load(open("say.json", encoding="utf-8")))
    k = Kokoro("model.onnx", "voices.bin")
    split = re.compile(r"\b(" + "|".join(re.escape(w) for w in sorted(say, key=len, reverse=True)) + r")\b")
    for key, text in phrases[part::parts]:
        path = os.path.join(out, key + ".mp3")
        if os.path.exists(path):
            continue
        bits = [say[b] if b in say else (k.tokenizer.phonemize(b.strip(), LANG) if re.search(r"\w", b) else b.strip())
                for b in split.split(text) if b.strip()]
        ph = re.sub(r"\s+([,.!?])", r"\1", " ".join(bits))
        a, rate = k.create(ph, voice=VOICE, speed=SPEED, is_phonemes=True)
        sf.write(path, tidy(a, rate), rate, format="MP3", bitrate_mode="CONSTANT", compression_level=0.8)


if __name__ == "__main__":
    main()
