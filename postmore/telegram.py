"""A small wrapper around the Telegram Bot API (https://core.telegram.org/bots/api)."""

from __future__ import annotations

import json

import httpx

API_URL = "https://api.telegram.org"
LONG_POLL_SECONDS = 25


class TelegramError(RuntimeError):
    """A Telegram Bot API call failed."""


class Telegram:
    def __init__(self, token: str, *, transport: httpx.BaseTransport | None = None):
        self._token = token
        self._http = httpx.Client(base_url=API_URL, timeout=LONG_POLL_SECONDS + 20, transport=transport)

    def _call(self, method: str, *, files: dict | None = None, **params):
        payload = {key: value for key, value in params.items() if value is not None}
        if files:
            form = {key: value if isinstance(value, str) else json.dumps(value) for key, value in payload.items()}
            response = self._http.post(f"/bot{self._token}/{method}", data=form, files=files)
        else:
            response = self._http.post(f"/bot{self._token}/{method}", json=payload)
        body = response.json()
        if not body.get("ok"):
            raise TelegramError(f"{method} failed: {body.get('description', response.status_code)}")
        return body["result"]

    def me(self) -> dict:
        return self._call("getMe")

    def updates(self, offset: int | None) -> list[dict]:
        return self._call(
            "getUpdates",
            offset=offset,
            timeout=LONG_POLL_SECONDS,
            allowed_updates=["message", "callback_query"],
        )

    def send(self, chat_id, text: str, *, buttons: list[list[dict]] | None = None, html: bool = False) -> dict:
        return self._call(
            "sendMessage",
            chat_id=chat_id,
            text=text,
            parse_mode="HTML" if html else None,
            reply_markup={"inline_keyboard": buttons} if buttons else None,
            link_preview_options={"is_disabled": True},
        )

    def send_voice(self, chat_id, audio: bytes, caption: str | None = None) -> dict:
        """Send MP3 audio as a voice message, or as an audio file if Telegram refuses that."""
        files = {"voice": ("voiceover.mp3", audio, "audio/mpeg")}
        try:
            return self._call("sendVoice", files=files, chat_id=str(chat_id), caption=caption)
        except TelegramError:
            files = {"audio": ("voiceover.mp3", audio, "audio/mpeg")}
            return self._call("sendAudio", files=files, chat_id=str(chat_id), caption=caption)

    def typing(self, chat_id, action: str = "typing") -> None:
        try:
            self._call("sendChatAction", chat_id=chat_id, action=action)
        except (TelegramError, httpx.HTTPError):
            pass

    def answer(self, callback_id: str, text: str | None = None) -> None:
        try:
            self._call("answerCallbackQuery", callback_query_id=callback_id, text=text)
        except (TelegramError, httpx.HTTPError):
            pass

    def download(self, file_id: str) -> bytes:
        path = self._call("getFile", file_id=file_id)["file_path"]
        response = self._http.get(f"/file/bot{self._token}/{path}")
        response.raise_for_status()
        return response.content
