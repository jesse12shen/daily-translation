"""Database tables, following backend-design.md's data model."""
from datetime import date, datetime, timezone
from enum import Enum
from typing import Optional

from sqlalchemy import Column, Text, UniqueConstraint
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class RoundStatus(str, Enum):
    in_progress = "in_progress"
    complete = "complete"


class Role(str, Enum):
    player = "player"
    host = "host"


class MessageKind(str, Enum):
    attempt = "attempt"
    question = "question"
    feedback = "feedback"


class Player(SQLModel, table=True):
    # A player is whoever the issuer says they are: matched on (issuer, subject), never on email.
    __table_args__ = (UniqueConstraint("auth_issuer", "auth_id", name="uq_player_issuer_subject"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    auth_issuer: str = Field(default="dev", max_length=255)  # the ID token's "iss", or "dev" for dev sign-in
    auth_id: str = Field(max_length=255)  # the ID token's "sub" (the email for dev sign-in)
    email: Optional[str] = Field(default=None, max_length=255)  # for display only, never for matching
    native_language: str = Field(default="en", max_length=16)
    target_language: str = Field(default="zh", max_length=16)
    level: int = Field(default=1)
    answers_mode: bool = Field(default=False)
    created_at: datetime = Field(default_factory=utcnow)


class DailySentence(SQLModel, table=True):
    __tablename__ = "daily_sentence"
    __table_args__ = (UniqueConstraint("language", "level", "date", name="uq_sentence_lang_level_date"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    language: str = Field(index=True, max_length=16)
    level: int
    date: date
    text: str = Field(sa_column=Column(Text, nullable=False))
    reference_translation: str = Field(sa_column=Column(Text, nullable=False))
    notes: str = Field(default="", sa_column=Column(Text, nullable=False, default=""))
    created_at: datetime = Field(default_factory=utcnow)


class Round(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("player_id", "sentence_id", name="uq_round_player_sentence"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    player_id: int = Field(foreign_key="player.id", index=True)
    sentence_id: int = Field(foreign_key="daily_sentence.id", index=True)
    status: RoundStatus = Field(default=RoundStatus.in_progress)
    attempts: int = Field(default=0)
    started_at: datetime = Field(default_factory=utcnow)
    completed_at: Optional[datetime] = None


class Message(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    round_id: int = Field(foreign_key="round.id", index=True)
    role: Role
    kind: MessageKind
    content: str = Field(sa_column=Column(Text, nullable=False))
    # Token usage of the LLM call that produced a host message (for per-player cost logging).
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    created_at: datetime = Field(default_factory=utcnow, index=True)
