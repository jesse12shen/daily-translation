"""Request/response bodies (camelCase on the wire, as in the design's endpoint list)."""
from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class TodayOut(CamelModel):
    id: int
    language: str
    language_name: str
    level: int
    date: date
    text: str  # never the reference translation


class StartRoundIn(CamelModel):
    sentence_id: int


class MessageOut(CamelModel):
    id: int
    role: str
    kind: str
    content: str
    created_at: datetime


class RoundOut(CamelModel):
    id: int
    status: str
    attempts: int
    started_at: datetime
    completed_at: Optional[datetime]
    sentence: TodayOut
    messages: list[MessageOut]


class PostMessageIn(CamelModel):
    text: str = Field(min_length=1)
    kind: Literal["attempt", "question"] = "attempt"


class PostMessageOut(CamelModel):
    reply: str
    verdict: Literal["correct", "partial", "question"]
    status: str


class PlayerOut(CamelModel):
    id: int
    auth_issuer: str
    auth_id: str
    email: Optional[str] = None
    native_language: str
    target_language: str
    level: int
    answers_mode: bool


class PlayerPatch(CamelModel):
    answers_mode: Optional[bool] = None
    target_language: Optional[str] = None
    native_language: Optional[str] = None
    level: Optional[int] = Field(default=None, ge=1)


class DevLoginIn(CamelModel):
    email: str = Field(min_length=3, max_length=255)


# --- LLM JSON contracts (validated with Pydantic) ---


class FeedbackJSON(BaseModel):
    verdict: Literal["correct", "partial", "question"]
    reply: str


class SentenceJSON(BaseModel):
    text: str
    reference_translation: str
    notes: str = ""


class AuthConfigOut(CamelModel):
    mode: Literal["oidc", "dev"]
