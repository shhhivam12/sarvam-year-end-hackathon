"""Settings for the bot, read from the environment and the local .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IST = timezone(timedelta(hours=5, minutes=30))

# Indian languages the bot can write and speak in, plus English.
# Each one is supported by both translation (Mayura) and text to speech (Bulbul).
LANGUAGES = {
    "hi-IN": "Hindi",
    "bn-IN": "Bengali",
    "gu-IN": "Gujarati",
    "kn-IN": "Kannada",
    "ml-IN": "Malayalam",
    "mr-IN": "Marathi",
    "od-IN": "Odia",
    "pa-IN": "Punjabi",
    "ta-IN": "Tamil",
    "te-IN": "Telugu",
    "en-IN": "English",
}
ENGLISH = "en-IN"

MAX_VOICE_NOTE_SECONDS = 30
MAX_POST_CHARACTERS = 600


def load_env(path: Path = ROOT / ".env") -> None:
    """Copy KEY=value lines from a .env file into the environment, without overriding it."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    sarvam_api_key: str
    telegram_bot_token: str
    channel_id: str
    daily_limit: int
    reminder_hour: int
    chat_model: str
    second_model: str
    speech_model: str
    data_dir: Path

    def missing(self) -> list[str]:
        """Names of required settings that are still empty."""
        required = {
            "SARVAM_API_KEY": self.sarvam_api_key,
            "TELEGRAM_BOT_TOKEN": self.telegram_bot_token,
        }
        return [name for name, value in required.items() if not value]


def load_settings() -> Settings:
    load_env()
    env = os.environ.get
    return Settings(
        sarvam_api_key=env("SARVAM_API_KEY", ""),
        telegram_bot_token=env("TELEGRAM_BOT_TOKEN", ""),
        channel_id=env("TELEGRAM_CHANNEL_ID", ""),
        daily_limit=int(env("DAILY_LIMIT_PER_CHAT", "40")),
        reminder_hour=int(env("REMINDER_HOUR_IST", "20")),
        chat_model=env("SARVAM_CHAT_MODEL", "sarvam-105b"),
        second_model=env("TOKEN_FACTORY_MODEL", "gemma4"),
        speech_model=env("BULBUL_MODEL", "bulbul:v3"),
        data_dir=Path(env("DATA_DIR", str(ROOT / "data"))),
    )
