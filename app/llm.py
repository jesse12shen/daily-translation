"""One LLM abstraction for the whole app.

`get_llm()` returns an object with two methods, `generate_sentence` and `give_feedback`.
The provider and model are config values (LLM_PROVIDER, LLM_MODEL, LLM_BASE_URL); the API key
is read only from the environment and never reaches the browser.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Protocol

import httpx
from pydantic import ValidationError

from .config import Settings, get_settings, language_name
from .schemas import FeedbackJSON, SentenceJSON

log = logging.getLogger(__name__)
PROMPTS = Path(__file__).parent / "prompts"


@dataclass
class Usage:
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


@dataclass
class FeedbackContext:
    target_language: str
    native_language: str
    answers_mode: bool
    sentence: str
    reference_translation: str
    notes: str
    history: list[tuple[str, str, str]]  # (role, kind, content), oldest first
    player_text: str
    player_kind: str  # "attempt" | "question"


class HostLLM(Protocol):
    def generate_sentence(
        self, language: str, level: int, native_language: str, avoid: list[str]
    ) -> tuple[SentenceJSON, Usage]: ...

    def give_feedback(self, ctx: FeedbackContext) -> tuple[FeedbackJSON, Usage]: ...


class LLMError(RuntimeError):
    pass


def _extract_json(text: str) -> dict:
    """Parse the first JSON object in a model reply (tolerates code fences or stray text)."""
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fenced:
        text = fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object in reply")
    return json.loads(text[start : end + 1])


def build_feedback_messages(ctx: FeedbackContext) -> list[dict]:
    system = (PROMPTS / "game_prompt.md").read_text() + "\n\n" + (PROMPTS / "app_context.md").read_text().format(
        target_language=language_name(ctx.target_language),
        native_language=language_name(ctx.native_language),
        answers_mode="ON" if ctx.answers_mode else "OFF",
        sentence=ctx.sentence,
        reference_translation=ctx.reference_translation,
        notes=ctx.notes or "(none)",
    )
    messages: list[dict] = [{"role": "system", "content": system}]
    for role, kind, content in ctx.history:
        if role == "player":
            messages.append({"role": "user", "content": f"{kind.upper()}: {content}"})
        else:
            messages.append({"role": "assistant", "content": content})
    messages.append({"role": "user", "content": f"{ctx.player_kind.upper()}: {ctx.player_text}"})
    return messages


class OpenAICompatibleLLM:
    """Calls any OpenAI-style /chat/completions endpoint (OpenRouter, OpenAI, local servers...)."""

    def __init__(self, settings: Settings):
        if not settings.llm_api_key:
            raise LLMError("LLM_API_KEY is not set; use LLM_PROVIDER=fake to run without a key")
        self.settings = settings

    def _chat(self, messages: list[dict]) -> tuple[str, Usage]:
        s = self.settings
        resp = httpx.post(
            f"{s.llm_base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {s.llm_api_key}"},
            json={"model": s.llm_model, "messages": messages, "temperature": 0.7},
            timeout=s.llm_timeout_seconds,
        )
        if resp.status_code >= 400:
            raise LLMError(f"LLM call failed with HTTP {resp.status_code}")
        data = resp.json()
        usage = data.get("usage") or {}
        return data["choices"][0]["message"]["content"], Usage(
            usage.get("prompt_tokens"), usage.get("completion_tokens")
        )

    def _chat_json(self, messages: list[dict], model_cls):
        last_err: Exception | None = None
        for _ in range(2):  # one retry on malformed JSON
            text, usage = self._chat(messages)
            try:
                return model_cls.model_validate(_extract_json(text)), usage
            except (ValueError, ValidationError) as e:
                last_err = e
                log.warning("LLM returned invalid JSON, retrying: %s", e)
        raise LLMError(f"LLM did not return valid JSON: {last_err}")

    def generate_sentence(self, language, level, native_language, avoid):
        prompt = (PROMPTS / "sentence_prompt.md").read_text().format(
            language_name=language_name(language),
            native_name=language_name(native_language),
            level=level,
            avoid="\n".join(f"- {a}" for a in avoid) or "(none yet)",
        )
        return self._chat_json([{"role": "user", "content": prompt}], SentenceJSON)

    def give_feedback(self, ctx):
        return self._chat_json(build_feedback_messages(ctx), FeedbackJSON)


# ---------------------------------------------------------------------------
# Fake LLM: lets the app and tests run with no API key.
# ---------------------------------------------------------------------------

FAKE_BANK: dict[str, list[tuple[str, str, str]]] = {
    "zh": [
        ("我每天早上喝一杯热咖啡，然后坐公交车去上班。", "Every morning I drink a cup of hot coffee, then take the bus to work.", "杯 is a measure word for cups; 然后 means 'then'."),
        ("周末我们常常去公园散步，看看花和小鸟。", "On weekends we often go for a walk in the park and look at the flowers and birds.", "Verb doubling (看看) softens the verb."),
        ("妈妈在厨房做饭，我在客厅帮弟弟写作业。", "Mom is cooking in the kitchen, and I'm helping my little brother with homework in the living room.", "在 + place + verb describes where an action happens."),
    ],
    "ja": [
        ("毎朝、駅の近くのパン屋で朝ごはんを買います。", "Every morning I buy breakfast at the bakery near the station.", "で marks where an action happens."),
        ("雨が降っているので、今日は家で本を読みます。", "Because it's raining, I'll read a book at home today.", "ので gives a reason."),
    ],
    "es": [
        ("Todas las mañanas mi hermana camina al trabajo con su perro.", "Every morning my sister walks to work with her dog.", "Todas las mañanas = every morning."),
        ("Después de cenar, nos gusta ver una película en el sofá.", "After dinner, we like to watch a movie on the sofa.", "Nos gusta + infinitive = we like to."),
    ],
    "fr": [
        ("Le samedi, je fais les courses au marché près de chez moi.", "On Saturdays, I do the shopping at the market near my home.", "Le samedi (with le) means every Saturday."),
        ("Il pleut beaucoup aujourd'hui, alors je prends mon parapluie.", "It's raining a lot today, so I'm taking my umbrella.", "Alors = so."),
    ],
}

_WORD = re.compile(r"[a-z']+")


def _overlap(a: str, b: str) -> float:
    wa, wb = set(_WORD.findall(a.lower())), set(_WORD.findall(b.lower()))
    if not wb:
        return 0.0
    return len(wa & wb) / len(wb)


class FakeLLM:
    def generate_sentence(self, language, level, native_language, avoid):
        bank = FAKE_BANK.get(language) or [
            (f"[{language}] sample sentence", "Sample sentence", "Fake LLM mode: add a real LLM key for this language.")
        ]
        for text, ref, notes in bank:
            if all(SequenceMatcher(None, text, a).ratio() < 0.85 for a in avoid):
                return SentenceJSON(text=text, reference_translation=ref, notes=notes), Usage(0, 0)
        # Bank exhausted: vary the last one so the unique-per-day row still differs.
        text, ref, notes = bank[len(avoid) % len(bank)]
        return SentenceJSON(text=f"{text} ({len(avoid) + 1})", reference_translation=ref, notes=notes), Usage(0, 0)

    def give_feedback(self, ctx):
        head = f"「{ctx.sentence}」\n"
        if ctx.player_kind == "question":
            if ctx.answers_mode:
                return FeedbackJSON(verdict="question", reply=head + f"(fake host) Answers mode is on. The translation is: {ctx.reference_translation}"), Usage(0, 0)
            return FeedbackJSON(verdict="question", reply=head + "(fake host) Good question! Which words in the sentence do you already recognise?"), Usage(0, 0)
        score = _overlap(ctx.player_text, ctx.reference_translation)
        if score >= 0.6:
            return FeedbackJSON(verdict="correct", reply=head + f"(fake host) Correct! Teaching point: {ctx.notes}"), Usage(0, 0)
        return FeedbackJSON(verdict="partial", reply=head + "(fake host) You've got part of it. Look again at the parts you skipped: what is each one doing?"), Usage(0, 0)


def get_llm(settings: Settings | None = None) -> HostLLM:
    settings = settings or get_settings()
    if settings.llm_provider == "fake":
        return FakeLLM()
    if settings.llm_provider == "openai_compatible":
        return OpenAICompatibleLLM(settings)
    raise LLMError(f"Unknown LLM_PROVIDER: {settings.llm_provider}")
