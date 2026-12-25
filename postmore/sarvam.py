"""A thin client for the Sarvam AI APIs the bot uses. One method per product.

Request and response shapes follow https://docs.sarvam.ai (API reference).
"""

from __future__ import annotations

import base64
import io
import json
import time
import zipfile

import httpx

BASE_URL = "https://api.sarvam.ai"
TRANSLATE_LIMIT = 900  # Mayura accepts 1,000 characters per call.
CLONE_TEXT_LIMIT = 1000  # Voice cloning accepts 1,000 characters per call.
SPEECH_TEXT_LIMIT = 2500  # Bulbul accepts 2,500 characters per call.
DOCUMENT_POLL_SECONDS = 2
DOCUMENT_TIMEOUT_SECONDS = 120
DOCUMENT_DONE = {"completed", "partially_completed"}
DOCUMENT_FAILED = {"failed", "rejected"}


class SarvamError(RuntimeError):
    """A Sarvam API call failed."""


def split_text(text: str, limit: int) -> list[str]:
    """Split text into pieces of at most `limit` characters, at paragraph or sentence ends."""
    pieces: list[str] = []
    current = ""
    for paragraph in text.split("\n"):
        for sentence in _sentences(paragraph):
            while len(sentence) > limit:
                if current:
                    pieces.append(current)
                    current = ""
                pieces.append(sentence[:limit])
                sentence = sentence[limit:]
            if len(current) + len(sentence) > limit:
                pieces.append(current)
                current = ""
            current += sentence
        current += "\n"
    if current.strip():
        pieces.append(current)
    return [piece.strip("\n") for piece in pieces if piece.strip()]


def _sentences(paragraph: str) -> list[str]:
    out, start = [], 0
    for index, char in enumerate(paragraph):
        if char in ".!?।" and index + 1 < len(paragraph) and paragraph[index + 1] == " ":
            out.append(paragraph[start : index + 2])
            start = index + 2
    out.append(paragraph[start:])
    return [part for part in out if part]


class Sarvam:
    def __init__(self, api_key: str, *, timeout: float = 90.0, transport: httpx.BaseTransport | None = None):
        self._http = httpx.Client(
            base_url=BASE_URL,
            headers={"api-subscription-key": api_key},
            timeout=timeout,
            transport=transport,
        )

    # -- helpers ---------------------------------------------------------

    @staticmethod
    def _data(response: httpx.Response) -> dict:
        if response.status_code >= 400:
            request = response.request
            raise SarvamError(f"{request.method} {request.url.path} returned {response.status_code}: {response.text[:300]}")
        return response.json()

    # -- Saaras: speech to text -----------------------------------------

    def transcribe(self, audio: bytes, filename: str, mime: str) -> tuple[str, str | None]:
        """Saaras v4: turn a voice note (up to 30 seconds) into text. Returns (text, language code)."""
        data = self._data(
            self._http.post(
                "/speech-to-text",
                files={"file": (filename, audio, mime)},
                data={"model": "saaras:v4", "language_code": "unknown"},
            )
        )
        return data.get("transcript", "").strip(), data.get("language_code")

    # -- Dictate: speech to clean text ----------------------------------

    def dictate(self, audio: bytes, filename: str, mime: str) -> str:
        """Dictate: the speaker's own words as clean text, with fillers and false starts removed."""
        data = self._data(
            self._http.post(
                "/v2/dictate",
                files={"file": (filename, audio, mime)},
                data={"language_code": "auto", "style": json.dumps({"preset": "clean"})},
            )
        )
        return (data.get("text") or data.get("transcript") or "").strip()

    # -- Sarvam 105B and Token Factory: chat ----------------------------

    def chat(self, model: str, system: str, user: str, *, max_tokens: int = 1500, temperature: float = 0.7) -> str:
        """Chat completion. `sarvam-105b` is Sarvam's own model; other IDs are Token Factory models."""
        data = self._data(
            self._http.post(
                "/v2/chat/completions",
                json={
                    "model": model,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                },
            )
        )
        content = data["choices"][0]["message"].get("content")
        if not content:
            raise SarvamError(f"{model} returned no text (finish reason: {data['choices'][0].get('finish_reason')})")
        return content.strip()

    # -- Sarvam Prism: decisions ----------------------------------------

    def decide(self, state: str, questions: dict) -> dict:
        """Sarvam Prism: answer yes/no, choice and score questions with a probability for each option."""
        data = self._data(
            self._http.post("/v2/systemone", json={"model": "sarvam-prism", "state": state, "questions": questions})
        )
        return data["answers"]

    # -- Mayura: translation --------------------------------------------

    def translate(self, text: str, target: str, source: str = "auto") -> str:
        """Mayura: translate short text between English and Indian languages, in an everyday tone."""
        parts = []
        for piece in split_text(text, TRANSLATE_LIMIT):
            data = self._data(
                self._http.post(
                    "/translate",
                    json={
                        "input": piece,
                        "source_language_code": source,
                        "target_language_code": target,
                        "model": "mayura:v1",
                        "mode": "modern-colloquial",
                    },
                )
            )
            parts.append(data["translated_text"].strip())
        return "\n\n".join(parts)

    # -- Bulbul: text to speech -----------------------------------------

    def speak(self, text: str, language: str, model: str) -> bytes:
        """Bulbul: read text aloud in an Indian language. Returns MP3 bytes."""
        data = self._data(
            self._http.post(
                "/text-to-speech",
                json={
                    "text": text[:SPEECH_TEXT_LIMIT],
                    "language_code": language,
                    "model": model,
                    "output_audio_codec": "mp3",
                    "enable_preprocessing": True,
                },
            )
        )
        return b"".join(base64.b64decode(chunk) for chunk in data["audios"])

    # -- Content Studio: instant voice cloning --------------------------

    def create_voice(self, audio: bytes, filename: str, mime: str, name: str, language: str) -> str:
        """Content Studio voice cloning: save a voice from a short reference clip. Returns its ID."""
        data = self._data(
            self._http.post(
                "/voices/create",
                files={"file": (filename, audio, mime)},
                data={"name": name, "language": language},
            )
        )
        return data["data"]["voice_id"]

    def speak_as(self, voice_id: str, text: str, language: str) -> bytes:
        """Content Studio voice cloning: read text aloud in a saved cloned voice. Returns MP3 bytes."""
        data = self._data(
            self._http.post(
                "/voices/clone",
                files={
                    "voice_id": (None, voice_id),
                    "text": (None, text[:CLONE_TEXT_LIMIT]),
                    "language_code": (None, language),
                    "output_audio_codec": (None, "mp3"),
                },
            )
        )
        return base64.b64decode(data.get("audio_b64") or data["audio"])

    def delete_voice(self, voice_id: str) -> None:
        self._data(self._http.delete(f"/voices/delete/{voice_id}"))

    # -- Document AI: read a photo or PDF -------------------------------

    def read_document(self, content: bytes, filename: str, mime: str) -> str:
        """Document AI (Sarvam Vision): read a photo or PDF and return its text as Markdown."""
        job = self._data(
            self._http.post(
                "/doc-ai/v1/job/parse",
                files={"file": (filename, content, mime)},
                data={"output_format": "md"},
            )
        )
        job_id = job["job_id"]
        deadline = time.monotonic() + DOCUMENT_TIMEOUT_SECONDS
        while True:
            status = self._data(self._http.get(f"/doc-ai/v1/job/{job_id}/status"))["status"]
            if status in DOCUMENT_DONE:
                break
            if status in DOCUMENT_FAILED:
                raise SarvamError(f"Document AI could not read the file (status: {status})")
            if time.monotonic() > deadline:
                raise SarvamError("Document AI took too long to read the file")
            time.sleep(DOCUMENT_POLL_SECONDS)
        link = self._data(self._http.get(f"/doc-ai/v1/job/{job_id}/download-url"))["url"]
        archive = httpx.get(link, timeout=60, follow_redirects=True)
        archive.raise_for_status()
        return _markdown_from_zip(archive.content)


def _markdown_from_zip(content: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(content)) as bundle:
        names = sorted(name for name in bundle.namelist() if name.lower().endswith(".md"))
        return "\n\n".join(bundle.read(name).decode("utf-8", errors="replace") for name in names).strip()
