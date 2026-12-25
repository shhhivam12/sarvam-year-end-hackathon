"""Call each Sarvam product the bot uses once, with small real inputs, and report what works.

Run it after adding SARVAM_API_KEY to .env:  python check.py
Add --voice path/to/your-own-voice.wav to also check voice cloning with your own voice.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from postmore.config import ENGLISH, LANGUAGES, ROOT, load_settings
from postmore.pipeline import Pipeline, parse_draft, WRITER_RULES
from postmore.sarvam import Sarvam

SAMPLE_LINE = "आज मैंने अपना पहला टेलीग्राम बॉट बनाया और वह चल गया।"
SAMPLE_NOTE = "Today I built my first Telegram bot. It took four hours and it finally replied to me."
SAMPLE_DOCUMENT = ROOT / "docs" / "blueprint-sketch.png"
MIN_AUDIO_BYTES = 1000


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--voice", type=Path, help="a 10 to 15 second recording of your own voice")
    args = parser.parse_args()

    settings = load_settings()
    if not settings.sarvam_api_key:
        print("Add SARVAM_API_KEY to the .env file first.")
        return 1
    sarvam = Sarvam(settings.sarvam_api_key)
    results: list[tuple[str, bool, str]] = []
    shared: dict = {}

    def step(name: str, action) -> None:
        try:
            results.append((name, True, str(action())[:90]))
        except Exception as error:  # report every failure and keep checking the rest
            results.append((name, False, f"{type(error).__name__}: {error}"[:200]))
        print(("ok   " if results[-1][1] else "FAIL ") + f"{name}: {results[-1][2]}", flush=True)

    def speak_hindi():
        shared["audio"] = sarvam.speak(SAMPLE_LINE, "hi-IN", settings.speech_model)
        assert len(shared["audio"]) > MIN_AUDIO_BYTES, "audio is too small"
        return f"{len(shared['audio'])} bytes of MP3"

    def transcribe():
        text, language = sarvam.transcribe(shared["audio"], "check.mp3", "audio/mpeg")
        assert text, "empty transcript"
        return f"[{language}] {text}"

    def dictate():
        text = sarvam.dictate(shared["audio"], "check.mp3", "audio/mpeg")
        assert text, "empty text"
        return text

    def write():
        shared["draft"] = parse_draft(sarvam.chat(settings.chat_model, WRITER_RULES, SAMPLE_NOTE))
        assert shared["draft"].body, "no post body"
        return f"{len(shared['draft'].hooks)} opening lines; {shared['draft'].body}"

    def build():
        post = Pipeline(sarvam, settings).build(SAMPLE_NOTE, "hi-IN")
        assert post.text and post.ready is not None, "no post or no Prism score"
        shared["post"] = post
        return f"Prism {post.ready:.0%} ready; {post.text}"

    def second_model():
        reply = sarvam.chat(settings.second_model, WRITER_RULES, SAMPLE_NOTE)
        assert parse_draft(reply).body, "no post body"
        return reply.replace("\n", " ")

    def read_document():
        text = sarvam.read_document(SAMPLE_DOCUMENT.read_bytes(), SAMPLE_DOCUMENT.name, "image/png")
        assert text, "no text read"
        return text.replace("\n", " ")

    def language(code: str):
        def run():
            text = sarvam.translate(SAMPLE_NOTE, target=code, source=ENGLISH)
            audio = sarvam.speak(text, code, settings.speech_model)
            assert text and len(audio) > MIN_AUDIO_BYTES, "no text or audio"
            return f"{text[:50]} | {len(audio)} bytes of MP3"
        return run

    def clone():
        sample = args.voice.read_bytes()
        voice_id = sarvam.create_voice(sample, args.voice.name, "audio/wav", "postmore-check", ENGLISH)
        try:
            audio = sarvam.speak_as(voice_id, SAMPLE_NOTE, ENGLISH)
            assert len(audio) > MIN_AUDIO_BYTES, "audio is too small"
            return f"{len(audio)} bytes of MP3 in the cloned voice"
        finally:
            sarvam.delete_voice(voice_id)

    step("Bulbul text to speech", speak_hindi)
    if "audio" in shared:
        step("Saaras speech to text", transcribe)
        step("Dictate clean text", dictate)
    step(f"Sarvam 105B writing ({settings.chat_model})", write)
    step("Pipeline with Sarvam Prism and Mayura", build)
    step(f"Token Factory second model ({settings.second_model})", second_model)
    step("Document AI reading an image", read_document)
    for code, name in LANGUAGES.items():
        if code != ENGLISH:
            step(f"Translate and speak in {name}", language(code))
    if args.voice:
        step("Content Studio voice cloning", clone)
    else:
        print("skip Content Studio voice cloning: pass --voice with a recording of your own voice")

    failed = [name for name, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)} of {len(results)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
