"""Checks for the bot's own logic, with Sarvam and Telegram replaced by stand-ins."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from postmore.app import App
from postmore.config import IST, Settings
from postmore.pipeline import parse_draft
from postmore.sarvam import split_text
from postmore.store import Store, record_post, use_one


class FakeSarvam:
    def __init__(self):
        self.calls = []

    def transcribe(self, audio, filename, mime):
        self.calls.append("transcribe")
        return "aaj maine bot banaya", "hi-IN"

    def dictate(self, audio, filename, mime):
        self.calls.append("dictate")
        return "आज मैंने बॉट बनाया।"

    def chat(self, model, system, user, **_):
        self.calls.append(f"chat:{model}")
        return '{"hooks": ["I built a bot today.", "Four hours, one bot.", "My first bot works."], "body": "It replied to me."}'

    def decide(self, state, questions):
        self.calls.append("decide")
        if "hook" in questions:
            return {"hook": {"type": "choice", "choice": "b"}}
        return {"ready": {"type": "noul", "noul": 0.82}}

    def translate(self, text, target, source="auto"):
        self.calls.append(f"translate:{target}")
        return f"[{target}] {text}"

    def speak(self, text, language, model):
        self.calls.append(f"speak:{language}")
        return b"mp3-bytes"


class FakeTelegram:
    def __init__(self):
        self.sent = []
        self.voices = []

    def send(self, chat_id, text, *, buttons=None, html=False):
        self.sent.append((chat_id, text, buttons))

    def send_voice(self, chat_id, audio, caption=None):
        self.voices.append((chat_id, audio, caption))

    def typing(self, chat_id, action="typing"):
        pass

    def answer(self, callback_id, text=None):
        pass

    def download(self, file_id):
        return b"ogg-bytes"


def settings(folder: Path, daily_limit: int = 40) -> Settings:
    return Settings("key", "token", "", daily_limit, 20, "sarvam-105b", "gemma4", "bulbul:v3", folder)


def message(chat_id=7, **fields):
    return {"message": {"chat": {"id": chat_id, "type": "private"}, **fields}}


def press(data, chat_id=7):
    return {"callback_query": {"id": "1", "data": data, "message": {"chat": {"id": chat_id}}}}


class DraftTests(unittest.TestCase):
    def test_reads_json_inside_other_text(self):
        draft = parse_draft('Sure!\n{"hooks": ["A", "B"], "body": "C"}\nDone')
        self.assertEqual((draft.hooks, draft.body), (["A", "B"], "C"))

    def test_falls_back_to_plain_text(self):
        draft = parse_draft("First line\nThe rest of it")
        self.assertEqual((draft.hooks, draft.body), (["First line"], "The rest of it"))


class TextTests(unittest.TestCase):
    def test_pieces_stay_under_the_limit_and_keep_all_words(self):
        text = "One two three. Four five six. " * 20
        pieces = split_text(text, 50)
        self.assertTrue(all(len(piece) <= 50 for piece in pieces))
        self.assertEqual(" ".join(pieces).split(), text.split())


class StoreTests(unittest.TestCase):
    def test_streak_grows_on_next_day_and_resets_after_a_gap(self):
        chat = {}
        self.assertEqual(record_post(chat, date(2026, 12, 25)), 1)
        self.assertEqual(record_post(chat, date(2026, 12, 25)), 1)
        self.assertEqual(record_post(chat, date(2026, 12, 26)), 2)
        self.assertEqual(record_post(chat, date(2026, 12, 29)), 1)

    def test_daily_limit(self):
        chat = {}
        self.assertTrue(use_one(chat, date(2026, 12, 25), 2))
        self.assertTrue(use_one(chat, date(2026, 12, 25), 2))
        self.assertFalse(use_one(chat, date(2026, 12, 25), 2))
        self.assertTrue(use_one(chat, date(2026, 12, 26), 2))


class AppTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.sarvam, self.telegram = FakeSarvam(), FakeTelegram()
        self.app = self.make_app()

    def make_app(self, daily_limit=40):
        store = Store(self.folder / "state.json")
        now = lambda: datetime(2026, 12, 26, 10, 0, tzinfo=IST)
        return App(settings(self.folder, daily_limit), self.telegram, self.sarvam, store, now=now)

    def test_voice_note_becomes_a_post_in_the_spoken_language(self):
        self.app.handle(message(voice={"file_id": "f1", "duration": 12, "mime_type": "audio/ogg"}))
        _, text, buttons = self.telegram.sent[-1]
        self.assertIn("I heard:\naaj maine bot banaya", text)
        self.assertIn("Your post in Hindi:", text)
        self.assertIn("[hi-IN] Four hours, one bot.\n\nIt replied to me.", text)
        self.assertIn("82% ready", text)
        self.assertEqual(buttons[-1][0]["callback_data"], "mine")

    def test_long_voice_note_is_refused_before_any_sarvam_call(self):
        self.app.handle(message(voice={"file_id": "f1", "duration": 45}))
        self.assertIn("over 30 seconds", self.telegram.sent[-1][1])
        self.assertEqual(self.sarvam.calls, [])

    def test_buttons_translate_voice_and_approve(self):
        self.app.handle(message(text="I built a bot today"))
        self.app.handle(press("to:ta-IN"))
        self.assertIn("Your post in Tamil:\n\n[ta-IN] Four hours", self.telegram.sent[-1][1])
        self.app.handle(press("voice"))
        self.assertEqual(self.telegram.voices[-1][2], "Voiceover in Tamil")
        self.assertIn("speak:ta-IN", self.sarvam.calls)
        self.app.handle(press("ok"))
        self.assertIn("day 1 in a row", self.telegram.sent[-1][1])

    def test_another_take_uses_the_second_model(self):
        self.app.handle(message(text="I built a bot today"))
        self.app.handle(press("again"))
        self.assertIn("chat:gemma4", self.sarvam.calls)

    def test_keep_my_words_uses_dictate(self):
        self.app.handle(message(voice={"file_id": "f1", "duration": 12}))
        self.app.handle(press("mine"))
        self.assertIn("Your own words, tidied up:\n\nआज मैंने बॉट बनाया।", self.telegram.sent[-1][1])

    def test_language_choice_is_remembered(self):
        self.app.handle(press("lang:bn-IN"))
        self.app.handle(message(text="I built a bot today"))
        self.assertIn("Your post in Bengali:", self.telegram.sent[-1][1])

    def test_daily_limit_stops_new_posts(self):
        app = self.make_app(daily_limit=1)
        app.handle(message(text="first"))
        app.handle(message(text="second"))
        self.assertIn("today's limit", self.telegram.sent[-1][1])

    def test_button_without_a_post_explains_what_to_do(self):
        self.app.handle(press("voice"))
        self.assertIn("no post to work on yet", self.telegram.sent[-1][1])


if __name__ == "__main__":
    unittest.main()
