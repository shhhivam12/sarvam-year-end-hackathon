"""The steps that turn a note into a post. Each step uses one Sarvam product."""

from __future__ import annotations

import json
from dataclasses import dataclass

from .config import ENGLISH, MAX_POST_CHARACTERS, Settings
from .sarvam import Sarvam, SarvamError

WRITER_RULES = """You write short social media posts for someone who wants to post more online.
You get a note in their own words. It may be in any Indian language, or mixed with English.
Rules:
- Use only what the note says. Never invent numbers, names, results or feelings.
- Write in English, in the first person, in plain everyday words.
- No hashtags, no emojis, and no advice to the reader.
Reply with JSON only, in exactly this shape:
{"hooks": ["first opening line", "second opening line", "third opening line"], "body": "the rest of the post"}
Each opening line is under 90 characters and takes a different angle. The body is under 400 characters."""

HOOK_QUESTION = "Which opening line would make a reader stop and read on, while staying true to the note?"
READY_QUESTION = "Is this post clear, specific and ready to publish without edits?"
READY_CRITERIA = {
    "true": "A reader understands what happened, and it reads like a real person wrote it",
    "false": "It is vague, confusing, or claims things the note does not say",
}
HOOK_IDS = "abcdefgh"


@dataclass
class Draft:
    hooks: list[str]
    body: str


@dataclass
class Post:
    text_en: str
    text: str
    language: str
    ready: float | None
    model: str


def parse_draft(reply: str) -> Draft:
    """Read the writer's JSON reply. Falls back to treating the whole reply as the post."""
    start, end = reply.find("{"), reply.rfind("}")
    if start != -1 and end > start:
        try:
            data = json.loads(reply[start : end + 1])
            hooks = [str(hook).strip() for hook in data.get("hooks", []) if str(hook).strip()]
            body = str(data.get("body", "")).strip()
            if hooks and body:
                return Draft(hooks=hooks, body=body)
        except (ValueError, AttributeError):
            pass
    text = reply.strip()
    first, _, rest = text.partition("\n")
    return Draft(hooks=[first.strip()], body=rest.strip() or first.strip())


class Pipeline:
    def __init__(self, sarvam: Sarvam, settings: Settings):
        self._sarvam = sarvam
        self._settings = settings

    def build(self, note: str, language: str, model: str | None = None) -> Post:
        """Write a post from a note, pick its best opening line, and put it in the chosen language."""
        model = model or self._settings.chat_model
        draft = parse_draft(self._sarvam.chat(model, WRITER_RULES, note))
        hook = self._best_hook(note, draft)
        text_en = hook if draft.body == hook else f"{hook}\n\n{draft.body}"
        text_en = text_en[:MAX_POST_CHARACTERS]
        return Post(
            text_en=text_en,
            text=self.translate(text_en, language),
            language=language,
            ready=self._readiness(note, text_en),
            model=model,
        )

    def translate(self, text_en: str, language: str) -> str:
        if language == ENGLISH:
            return text_en
        return self._sarvam.translate(text_en, target=language, source=ENGLISH)

    def _best_hook(self, note: str, draft: Draft) -> str:
        hooks = draft.hooks[: len(HOOK_IDS)]
        if len(hooks) < 2:
            return hooks[0]
        options = dict(zip(HOOK_IDS, hooks))
        try:
            answers = self._sarvam.decide(
                {"note": note, "post_body": draft.body},
                {"hook": {"type": "choice", "instructions": HOOK_QUESTION, "criteria": options}},
            )
            return options.get(answers["hook"]["choice"], hooks[0])
        except (SarvamError, KeyError):
            return hooks[0]

    def _readiness(self, note: str, post: str) -> float | None:
        try:
            answers = self._sarvam.decide(
                {"note": note, "post": post},
                {"ready": {"type": "noul", "instructions": READY_QUESTION, "criteria": READY_CRITERIA}},
            )
            return float(answers["ready"]["noul"])
        except (SarvamError, KeyError, TypeError, ValueError):
            return None
