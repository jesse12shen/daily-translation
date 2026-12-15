"""Game logic: daily sentences, rounds and per-message feedback."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, func, select

from .config import Settings
from .llm import FeedbackContext, HostLLM
from .models import DailySentence, Message, MessageKind, Player, Role, Round, RoundStatus, utcnow

log = logging.getLogger(__name__)

DUPLICATE_RATIO = 0.85
MAX_GENERATION_TRIES = 3


def today_utc() -> date:
    """One shared reset time for everyone: midnight UTC (see README, open choices)."""
    return datetime.now(timezone.utc).date()


def _recent_texts(session: Session, language: str, limit: int) -> list[str]:
    rows = session.exec(
        select(DailySentence.text)
        .where(DailySentence.language == language)
        .order_by(DailySentence.date.desc())
        .limit(limit)
    ).all()
    return list(rows)


def is_near_duplicate(text: str, previous: list[str]) -> bool:
    return any(SequenceMatcher(None, text, p).ratio() >= DUPLICATE_RATIO for p in previous)


def get_or_create_sentence(
    session: Session, llm: HostLLM, settings: Settings, language: str, level: int, day: date | None = None
) -> DailySentence:
    """Return the shared sentence for (language, level, day), generating it if missing."""
    day = day or today_utc()
    stmt = select(DailySentence).where(
        DailySentence.language == language, DailySentence.level == level, DailySentence.date == day
    )
    existing = session.exec(stmt).first()
    if existing:
        return existing

    avoid = _recent_texts(session, language, settings.recent_sentences_for_dedupe)
    candidate = None
    for _ in range(MAX_GENERATION_TRIES):
        generated, usage = llm.generate_sentence(language, level, "en", avoid)
        if not is_near_duplicate(generated.text, avoid):
            candidate = generated
            break
        log.info("Rejected near-duplicate sentence for %s level %s", language, level)
        avoid = [generated.text, *avoid]
    if candidate is None:
        raise HTTPException(503, "Could not generate a fresh sentence; try again shortly")

    row = DailySentence(
        language=language,
        level=level,
        date=day,
        text=candidate.text.strip(),
        reference_translation=candidate.reference_translation.strip(),
        notes=candidate.notes.strip(),
    )
    session.add(row)
    try:
        session.commit()
    except IntegrityError:  # another request created it first
        session.rollback()
        return session.exec(stmt).one()
    session.refresh(row)
    return row


def run_daily_job(session: Session, llm: HostLLM, settings: Settings, day: date | None = None) -> int:
    """Create today's sentence for every configured language and level. Returns how many exist."""
    count = 0
    for language in settings.language_list:
        for level in settings.level_list:
            try:
                get_or_create_sentence(session, llm, settings, language, level, day)
                count += 1
            except Exception:  # keep going for the other languages
                log.exception("Daily sentence failed for %s level %s", language, level)
    return count


def start_or_resume_round(session: Session, player: Player, sentence_id: int) -> Round:
    sentence = session.get(DailySentence, sentence_id)
    if not sentence:
        raise HTTPException(404, "Sentence not found")
    if sentence.date != today_utc():
        raise HTTPException(400, "That sentence isn't today's sentence")
    stmt = select(Round).where(Round.player_id == player.id, Round.sentence_id == sentence_id)
    rnd = session.exec(stmt).first()
    if rnd:
        return rnd
    rnd = Round(player_id=player.id, sentence_id=sentence_id)
    session.add(rnd)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        return session.exec(stmt).one()
    session.refresh(rnd)
    return rnd


def get_player_round(session: Session, player: Player, round_id: int) -> Round:
    rnd = session.get(Round, round_id)
    if not rnd or rnd.player_id != player.id:
        raise HTTPException(404, "Round not found")
    return rnd


def round_messages(session: Session, round_id: int) -> list[Message]:
    return list(session.exec(select(Message).where(Message.round_id == round_id).order_by(Message.id)).all())


def _check_caps(session: Session, settings: Settings, player: Player, rnd: Round) -> None:
    in_round = session.exec(
        select(func.count()).select_from(Message).where(Message.round_id == rnd.id, Message.role == Role.player)
    ).one()
    if in_round >= settings.max_messages_per_round:
        raise HTTPException(429, "You've reached the message limit for this round")
    since = utcnow() - timedelta(days=1)
    today_count = session.exec(
        select(func.count())
        .select_from(Message)
        .join(Round, Round.id == Message.round_id)
        .where(Round.player_id == player.id, Message.role == Role.player, Message.created_at >= since)
    ).one()
    if today_count >= settings.max_messages_per_day:
        raise HTTPException(429, "You've reached today's message limit")


def post_message(
    session: Session, llm: HostLLM, settings: Settings, player: Player, rnd: Round, text: str, kind: str
) -> tuple[str, str]:
    """Store the player's message, ask the host, store the reply. Returns (reply, verdict)."""
    text = text.strip()
    if len(text) > settings.max_message_length:
        raise HTTPException(422, f"Messages can be at most {settings.max_message_length} characters")
    if kind == "attempt" and rnd.status == RoundStatus.complete:
        raise HTTPException(409, "This round is already complete. Come back tomorrow for a new sentence!")
    _check_caps(session, settings, player, rnd)

    sentence = session.get(DailySentence, rnd.sentence_id)
    history = round_messages(session, rnd.id)[-settings.history_messages :]
    ctx = FeedbackContext(
        target_language=sentence.language,
        native_language=player.native_language,
        answers_mode=player.answers_mode,
        sentence=sentence.text,
        reference_translation=sentence.reference_translation,
        notes=sentence.notes,
        history=[(m.role.value, m.kind.value, m.content) for m in history],
        player_text=text,
        player_kind=kind,
    )
    feedback, usage = llm.give_feedback(ctx)
    verdict = feedback.verdict
    # A question never completes a round, whatever the model says.
    if kind == "question" and verdict == "correct":
        verdict = "question"

    player_kind = MessageKind.attempt if kind == "attempt" else MessageKind.question
    session.add(Message(round_id=rnd.id, role=Role.player, kind=player_kind, content=text))
    session.add(
        Message(
            round_id=rnd.id,
            role=Role.host,
            kind=MessageKind.feedback,
            content=feedback.reply,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
        )
    )
    if kind == "attempt":
        rnd.attempts += 1
    if verdict == "correct" and kind == "attempt":
        rnd.status = RoundStatus.complete
        rnd.completed_at = utcnow()
    session.add(rnd)
    session.commit()
    session.refresh(rnd)
    log.info(
        "player=%s round=%s tokens_in=%s tokens_out=%s", player.id, rnd.id, usage.prompt_tokens, usage.completion_tokens
    )
    return feedback.reply, verdict
