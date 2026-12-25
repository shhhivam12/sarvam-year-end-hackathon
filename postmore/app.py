"""What the bot does with each Telegram message and button press."""

from __future__ import annotations

import html
import logging
from datetime import datetime

import httpx

from .config import ENGLISH, IST, LANGUAGES, MAX_VOICE_NOTE_SECONDS, Settings
from .pipeline import Pipeline
from .sarvam import Sarvam, SarvamError
from .store import Store, record_post, use_one
from .telegram import Telegram, TelegramError

log = logging.getLogger("postmore")

DOCUMENT_TYPES = {"application/pdf": "document.pdf", "image/png": "image.png", "image/jpeg": "photo.jpg"}
OWN_WORDS = "own-words"
SAME_AS_SPOKEN = "auto"

WELCOME = (
    "Hi! I help you post more online.\n\n"
    "Send me a voice note of up to 30 seconds about something you did today, in any Indian language. "
    "I'll turn it into a post you can publish, in the language you choose, with a voiceover if you want one.\n\n"
    "You can also type a note, or send a photo or PDF, such as a certificate or a page of notes.\n\n"
    "/language chooses the language of your posts\n"
    "/myvoice makes voiceovers sound like you\n"
    "/channel sets a Telegram channel to publish to\n"
    "/remind asks you every evening what you did\n"
    "/streak shows how many days in a row you've posted"
)
TOO_LONG = f"That voice note is over {MAX_VOICE_NOTE_SECONDS} seconds. Please send a shorter one for now."
HEARD_NOTHING = "I couldn't make out any words in that. Could you try again, a little closer to the mic?"
LIMIT_REACHED = "You've reached today's limit for this bot. Please come back tomorrow."
NO_POST_YET = "There's no post to work on yet. Send me a voice note first."
FAILED = "Something went wrong on my side while working on that. Please try again in a minute."
UNSUPPORTED_FILE = "I can read photos, PNG or JPEG images and PDFs. That file is a different type."
VOICE_SAMPLE_ASK = (
    "Send me a voice note of 10 to 15 seconds in your own voice, speaking naturally.\n\n"
    "Please send only your own voice. I'll use it for your voiceovers, and /forgetvoice deletes it."
)
CHANNEL_HELP = (
    "To publish to your channel: add me to it as an admin, then send\n/channel @yourchannelname\n\n"
    "Send /channel off to stop."
)


def today() -> datetime:
    return datetime.now(IST)


class App:
    def __init__(self, settings: Settings, telegram: Telegram, sarvam: Sarvam, store: Store, now=today):
        self._settings = settings
        self._tg = telegram
        self._sarvam = sarvam
        self._store = store
        self._pipeline = Pipeline(sarvam, settings)
        self._now = now

    # -- entry points ----------------------------------------------------

    def handle(self, update: dict) -> None:
        """Handle one Telegram update. Never raises: problems are logged and the user is told."""
        chat_id = None
        try:
            if "callback_query" in update:
                query = update["callback_query"]
                chat_id = query["message"]["chat"]["id"]
                self._tg.answer(query["id"])
                self._on_button(chat_id, query.get("data", ""))
            elif "message" in update and update["message"]["chat"].get("type") == "private":
                chat_id = update["message"]["chat"]["id"]
                self._on_message(chat_id, update["message"])
        except (SarvamError, TelegramError, httpx.HTTPError) as error:
            log.warning("update failed: %s", error)
            if chat_id is not None:
                self._say(chat_id, FAILED)
        except Exception:  # keep the bot alive whatever one update does
            log.exception("unexpected error while handling an update")
            if chat_id is not None:
                self._say(chat_id, FAILED)

    def remind(self) -> None:
        """Ask everyone who opted in, once each evening, what they did today."""
        now = self._now()
        if now.hour < self._settings.reminder_hour:
            return
        day = now.date().isoformat()
        for chat_id, chat in self._store.chats().items():
            if chat.get("remind") and chat.get("reminded_on") != day and chat.get("last_post_day") != day:
                chat["reminded_on"] = day
                self._store.save()
                self._say(chat_id, "What did you do today? Send me a voice note and I'll turn it into a post.")

    # -- messages --------------------------------------------------------

    def _on_message(self, chat_id, message: dict) -> None:
        text = message.get("text", "")
        if text.startswith("/"):
            self._on_command(chat_id, text)
            return
        chat = self._store.chat(chat_id)
        media = message.get("voice") or message.get("audio")
        if media and chat.get("awaiting") == "voice_sample":
            self._save_voice(chat_id, chat, media)
        elif media:
            self._post_from_voice(chat_id, chat, media)
        elif message.get("photo"):
            self._post_from_document(chat_id, chat, message["photo"][-1]["file_id"], "photo.jpg", "image/jpeg")
        elif message.get("document"):
            document = message["document"]
            mime = document.get("mime_type", "")
            if mime in DOCUMENT_TYPES:
                self._post_from_document(chat_id, chat, document["file_id"], DOCUMENT_TYPES[mime], mime)
            else:
                self._say(chat_id, UNSUPPORTED_FILE)
        elif text.strip():
            chat.pop("last_voice", None)
            self._make_post(chat_id, chat, text.strip(), chat.get("language") or ENGLISH)

    def _on_command(self, chat_id, text: str) -> None:
        parts = text.split()
        command = parts[0].split("@")[0].lower()
        argument = parts[1] if len(parts) > 1 else ""
        chat = self._store.chat(chat_id)
        if command in ("/start", "/help"):
            self._say(chat_id, WELCOME)
        elif command == "/language":
            self._say(chat_id, "Which language should your posts be in?", self._language_buttons("lang", True))
        elif command == "/streak":
            streak = chat.get("streak", 0) if self._streak_alive(chat) else 0
            self._say(chat_id, f"You've posted {streak} day(s) in a row." if streak else "No streak yet. Post today to start one.")
        elif command == "/remind":
            chat["remind"] = not chat.get("remind", False)
            self._store.save()
            hour = self._settings.reminder_hour
            self._say(chat_id, f"I'll ask you every day at {hour}:00 IST." if chat["remind"] else "Reminders are off.")
        elif command == "/myvoice":
            chat["awaiting"] = "voice_sample"
            self._store.save()
            self._say(chat_id, VOICE_SAMPLE_ASK)
        elif command == "/forgetvoice":
            self._forget_voice(chat_id, chat)
        elif command == "/channel":
            self._set_channel(chat_id, chat, argument)
        else:
            self._say(chat_id, WELCOME)

    # -- making posts ----------------------------------------------------

    def _post_from_voice(self, chat_id, chat: dict, media: dict) -> None:
        if media.get("duration", 0) > MAX_VOICE_NOTE_SECONDS:
            self._say(chat_id, TOO_LONG)
            return
        if not self._allowed(chat_id, chat):
            return
        self._tg.typing(chat_id)
        mime = media.get("mime_type") or "audio/ogg"
        audio = self._tg.download(media["file_id"])
        note, spoken = self._sarvam.transcribe(audio, "note.ogg", mime)
        if not note:
            self._say(chat_id, HEARD_NOTHING)
            return
        chat["last_voice"] = {"file_id": media["file_id"], "mime": mime, "spoken": spoken}
        language = chat.get("language") or (spoken if spoken in LANGUAGES else ENGLISH)
        self._make_post(chat_id, chat, note, language, heard=note, counted=True)

    def _post_from_document(self, chat_id, chat: dict, file_id: str, filename: str, mime: str) -> None:
        if not self._allowed(chat_id, chat):
            return
        self._tg.typing(chat_id)
        text = self._sarvam.read_document(self._tg.download(file_id), filename, mime)
        if not text:
            self._say(chat_id, "I couldn't read any text in that file.")
            return
        chat.pop("last_voice", None)
        note = "This is the text of a document or photo I want to post about:\n\n" + text[:3000]
        self._make_post(chat_id, chat, note, chat.get("language") or ENGLISH, counted=True)

    def _make_post(self, chat_id, chat: dict, note: str, language: str, *, heard: str | None = None,
                   model: str | None = None, counted: bool = False) -> None:
        if not counted and not self._allowed(chat_id, chat):
            return
        self._tg.typing(chat_id)
        post = self._pipeline.build(note, language, model)
        chat["last"] = {"note": note, "text_en": post.text_en, "text": post.text, "language": language}
        self._store.save()
        lines = []
        if heard:
            lines.append(f"I heard:\n{heard}")
        lines.append(f"Your post in {LANGUAGES[language]}:")
        lines.append(post.text)
        if post.ready is not None:
            lines.append(f"Sarvam Prism rates it {post.ready:.0%} ready to post.")
        self._say(chat_id, "\n\n".join(lines), self._post_buttons(chat))

    # -- buttons ---------------------------------------------------------

    def _on_button(self, chat_id, data: str) -> None:
        chat = self._store.chat(chat_id)
        action, _, value = data.partition(":")
        if action == "lang":
            if value == SAME_AS_SPOKEN:
                chat.pop("language", None)
                reply = "Done. Your posts will be in the language you speak."
            elif value in LANGUAGES:
                chat["language"] = value
                reply = f"Done. Your posts will be in {LANGUAGES[value]}."
            else:
                return
            self._store.save()
            self._say(chat_id, reply)
            return
        last = chat.get("last")
        if not last:
            self._say(chat_id, NO_POST_YET)
            return
        if action == "ok":
            self._approve(chat_id, chat, last)
        elif action == "voice":
            self._voiceover(chat_id, chat, last)
        elif action == "translate":
            self._say(chat_id, "Which language?", self._language_buttons("to", False))
        elif action == "to" and value in LANGUAGES:
            if not self._allowed(chat_id, chat):
                return
            self._tg.typing(chat_id)
            last["text"] = self._pipeline.translate(last["text_en"], value)
            last["language"] = value
            self._store.save()
            self._say(chat_id, f"Your post in {LANGUAGES[value]}:\n\n{last['text']}", self._post_buttons(chat))
        elif action == "again":
            self._make_post(chat_id, chat, last["note"], self._post_language(chat, last), model=self._settings.second_model)
        elif action == "mine":
            self._own_words(chat_id, chat, last)

    def _approve(self, chat_id, chat: dict, last: dict) -> None:
        streak = record_post(chat, self._now().date())
        self._store.save()
        self._tg.send(chat_id, f"<code>{html.escape(last['text'])}</code>", html=True)
        published = False
        if chat.get("channel"):
            try:
                self._tg.send(chat["channel"], last["text"])
                published = True
            except TelegramError as error:
                log.warning("channel publish failed: %s", error)
                self._say(chat_id, f"I couldn't post to {chat['channel']}. Please check I'm an admin there.")
        where = f"Published to {chat['channel']}." if published else "Tap the text above to copy it, then paste it where you post."
        self._say(chat_id, f"{where}\n\nThat's day {streak} in a row. See you tomorrow!")

    def _voiceover(self, chat_id, chat: dict, last: dict) -> None:
        language = self._post_language(chat, last)
        if language not in LANGUAGES:
            self._say(chat_id, "I can't make a voiceover in that language yet.")
            return
        if not self._allowed(chat_id, chat):
            return
        self._tg.typing(chat_id, "record_voice")
        if chat.get("voice_id"):
            audio = self._sarvam.speak_as(chat["voice_id"], last["text"], language)
        else:
            audio = self._sarvam.speak(last["text"], language, self._settings.speech_model)
        self._tg.send_voice(chat_id, audio, caption=f"Voiceover in {LANGUAGES[language]}")

    def _own_words(self, chat_id, chat: dict, last: dict) -> None:
        voice = chat.get("last_voice")
        if not voice:
            self._say(chat_id, "That needs a voice note. Send me one and try again.")
            return
        if not self._allowed(chat_id, chat):
            return
        self._tg.typing(chat_id)
        text = self._sarvam.dictate(self._tg.download(voice["file_id"]), "note.ogg", voice["mime"])
        if not text:
            self._say(chat_id, HEARD_NOTHING)
            return
        last["text"] = text
        last["language"] = OWN_WORDS
        self._store.save()
        self._say(chat_id, f"Your own words, tidied up:\n\n{text}", self._post_buttons(chat))

    # -- voice, channel and limits --------------------------------------

    def _save_voice(self, chat_id, chat: dict, media: dict) -> None:
        if not self._allowed(chat_id, chat):
            return
        self._tg.typing(chat_id)
        mime = media.get("mime_type") or "audio/ogg"
        audio = self._tg.download(media["file_id"])
        _, spoken = self._sarvam.transcribe(audio, "sample.ogg", mime)
        language = spoken if spoken in LANGUAGES else ENGLISH
        chat["voice_id"] = self._sarvam.create_voice(audio, "sample.ogg", mime, f"postmore-{chat_id}", language)
        chat.pop("awaiting", None)
        self._store.save()
        self._say(chat_id, "Saved. Your voiceovers will now sound like you. /forgetvoice deletes it.")

    def _forget_voice(self, chat_id, chat: dict) -> None:
        voice_id = chat.pop("voice_id", None)
        chat.pop("awaiting", None)
        self._store.save()
        if voice_id:
            self._sarvam.delete_voice(voice_id)
        self._say(chat_id, "Your voice sample is deleted." if voice_id else "I don't have a voice sample for you.")

    def _set_channel(self, chat_id, chat: dict, argument: str) -> None:
        if argument.lower() == "off":
            chat.pop("channel", None)
            self._store.save()
            self._say(chat_id, "I won't publish to a channel any more.")
        elif argument.startswith("@"):
            chat["channel"] = argument
            self._store.save()
            self._say(chat_id, f"Done. When you approve a post, I'll publish it to {argument}.")
        else:
            self._say(chat_id, CHANNEL_HELP)

    def _allowed(self, chat_id, chat: dict) -> bool:
        if use_one(chat, self._now().date(), self._settings.daily_limit):
            self._store.save()
            return True
        self._say(chat_id, LIMIT_REACHED)
        return False

    def _streak_alive(self, chat: dict) -> bool:
        last = chat.get("last_post_day")
        if not last:
            return False
        gap = (self._now().date() - datetime.fromisoformat(last).date()).days
        return gap <= 1

    @staticmethod
    def _post_language(chat: dict, last: dict) -> str:
        if last["language"] == OWN_WORDS:
            return (chat.get("last_voice") or {}).get("spoken") or ENGLISH
        return last["language"]

    # -- small helpers ---------------------------------------------------

    def _say(self, chat_id, text: str, buttons: list[list[dict]] | None = None) -> None:
        try:
            self._tg.send(chat_id, text, buttons=buttons)
        except (TelegramError, httpx.HTTPError) as error:
            log.warning("could not send a message: %s", error)

    @staticmethod
    def _post_buttons(chat: dict) -> list[list[dict]]:
        rows = [
            [{"text": "✅ Approve", "callback_data": "ok"}, {"text": "🎙 Voiceover", "callback_data": "voice"}],
            [{"text": "🌐 Translate", "callback_data": "translate"}, {"text": "🔁 Another take", "callback_data": "again"}],
        ]
        if chat.get("last_voice"):
            rows.append([{"text": "✂️ Keep my own words", "callback_data": "mine"}])
        return rows

    @staticmethod
    def _language_buttons(prefix: str, with_auto: bool) -> list[list[dict]]:
        buttons = [{"text": name, "callback_data": f"{prefix}:{code}"} for code, name in LANGUAGES.items()]
        rows = [buttons[index : index + 3] for index in range(0, len(buttons), 3)]
        if with_auto:
            rows.append([{"text": "Same as I speak", "callback_data": f"{prefix}:{SAME_AS_SPOKEN}"}])
        return rows
