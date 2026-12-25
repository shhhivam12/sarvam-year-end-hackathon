"""Run the Post More bot: it listens for Telegram messages until you stop it."""

from __future__ import annotations

import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from postmore.app import App
from postmore.config import load_settings
from postmore.sarvam import Sarvam
from postmore.store import Store
from postmore.telegram import Telegram, TelegramError

WORKERS = 4
RETRY_SECONDS = 3

log = logging.getLogger("postmore")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its request lines would include the bot token

    settings = load_settings()
    missing = settings.missing()
    if missing:
        print("Add these to the .env file first: " + ", ".join(missing))
        return 1

    telegram = Telegram(settings.telegram_bot_token)
    app = App(settings, telegram, Sarvam(settings.sarvam_api_key), Store(settings.data_dir / "state.json"))
    log.info("Running as @%s. Press Ctrl+C to stop.", telegram.me().get("username"))

    offset = None
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        try:
            while True:
                try:
                    updates = telegram.updates(offset)
                except (httpx.HTTPError, TelegramError) as error:
                    log.warning("could not reach Telegram: %s", error)
                    time.sleep(RETRY_SECONDS)
                    continue
                for update in updates:
                    offset = update["update_id"] + 1
                    pool.submit(app.handle, update)
                app.remind()
        except KeyboardInterrupt:
            log.info("Stopping.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
