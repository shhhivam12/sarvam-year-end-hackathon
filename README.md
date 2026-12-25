# Post More (working title)

A Telegram bot that helps you keep the New Year resolution to post more online. You send a short voice note about your day, in any Indian language, and it sends back a post that is ready to publish, in the language you choose, with a voiceover if you want one.

An entry for the Sarvam Year-End Hackathon (25 to 30 December 2026), in the **Post More Online** track.

![A rough sketch of the main screen: a Telegram chat with the bot](docs/blueprint-sketch.png)

## Why

Posting regularly is hard to keep up. The hard part is rarely the writing, it's starting. Talking for 30 seconds is easy, so the bot does the rest, and it works in Indian languages, not only English.

## How it works

1. **You talk.** Send a voice note of up to 30 seconds. You can also type a note, or send a photo or PDF, such as a certificate or a page of notes.
2. **It writes.** The bot turns the note into a short post with three possible opening lines, picks the strongest one, and rates how ready the post is.
3. **You choose.** Buttons under the post let you translate it, hear a voiceover, ask for another take, or keep your own words, tidied up.
4. **You approve.** The bot gives you the final text to copy, or publishes it to your Telegram channel, and counts your streak.
5. **It comes back.** With `/remind`, the bot asks you every evening what you did that day.

## What each Sarvam product does here

| Sarvam product | What it does in the bot | Where in the code |
| --- | --- | --- |
| Saaras (speech to text) | Turns the voice note into text and detects the language spoken | `Sarvam.transcribe` |
| Sarvam 105B (chat) | Writes the post and three opening lines from the note | `Sarvam.chat`, `Pipeline.build` |
| Sarvam Prism (decisions) | Picks the best opening line and rates how ready the post is | `Sarvam.decide` |
| Mayura (translation) | Puts the post into the language you choose | `Sarvam.translate` |
| Bulbul (text to speech) | Reads the post aloud as a voiceover | `Sarvam.speak` |
| Dictate | "Keep my own words": your speech as clean text, with no rewriting | `Sarvam.dictate` |
| Document AI | Reads a photo or PDF so the bot can write a post about it | `Sarvam.read_document` |
| Token Factory | "Another take": a second draft from an open-weight model | `Sarvam.chat` with `TOKEN_FACTORY_MODEL` |
| Content Studio (voice cloning) | `/myvoice`: voiceovers in your own voice, from a sample you send | `Sarvam.create_voice`, `Sarvam.speak_as` |

## Languages

Posts and voiceovers work in Hindi, Bengali, Gujarati, Kannada, Malayalam, Marathi, Odia, Punjabi, Tamil, Telugu and English. Voice notes can be in any language Saaras understands.

## Set it up

You need Python 3.10 or later.

1. Get the code and install the one dependency:

   ```bash
   git clone https://github.com/shhhivam12/sarvam-year-end-hackathon.git
   cd sarvam-year-end-hackathon
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```

2. Copy the settings file:

   ```bash
   cp .env.example .env
   ```

3. Open `.env` and fill in two keys:
   - `SARVAM_API_KEY`: create one at [indus.sarvam.ai/key-management](https://indus.sarvam.ai/key-management).
   - `TELEGRAM_BOT_TOKEN`: message [@BotFather](https://t.me/BotFather) in Telegram, send `/newbot`, and copy the token it gives you.

4. Check that every Sarvam product responds with your key:

   ```bash
   .venv/bin/python check.py
   ```

5. Start the bot, then open it in Telegram and send `/start`:

   ```bash
   .venv/bin/python bot.py
   ```

## Commands in the chat

| Command | What it does |
| --- | --- |
| `/language` | Chooses the language of your posts |
| `/myvoice` | Saves a sample of your own voice for voiceovers |
| `/forgetvoice` | Deletes that voice sample |
| `/channel @name` | Publishes approved posts to your Telegram channel (add the bot as an admin first) |
| `/remind` | Turns the evening question on or off |
| `/streak` | Shows how many days in a row you've posted |

## Tests

```bash
.venv/bin/python -m unittest tests.test_core
```

These cover the bot's own logic, with Sarvam and Telegram replaced by stand-ins. `check.py` is the check against the real Sarvam APIs.

## Limits, honestly

- **Voice notes:** up to 30 seconds each.
- **Posting:** the bot publishes to a Telegram channel. For X, LinkedIn and others it gives you the text to copy; it does not post there for you.
- **Video:** the sketch shows a short video with the voiceover. That part isn't built yet.
- **Voice cloning:** only with a sample of your own voice. `/forgetvoice` deletes it from Sarvam.
- **Storage:** the bot keeps each chat's language, streak and latest post in `data/state.json` on the machine it runs on.
- **Daily limit:** each chat gets 40 requests a day, so one person can't use up the API credits.

## Status

- **25 December:** idea, track and sketch chosen. First version of the bot written, with tests for its own logic. Not yet run against the live Sarvam and Telegram APIs.
