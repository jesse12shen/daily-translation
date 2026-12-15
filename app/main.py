import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlmodel import Session
from starlette.middleware.sessions import SessionMiddleware

from .auth import current_player, get_or_create_player, rate_limit_key
from .config import LANGUAGE_NAMES, Settings, get_settings, language_name
from .db import get_session
from .game import (
    get_or_create_sentence,
    get_player_round,
    post_message,
    round_messages,
    run_daily_job,
    start_or_resume_round,
)
from .llm import HostLLM, LLMError, get_llm
from .models import DailySentence, Player, Round
from .schemas import (
    DevLoginIn,
    MessageOut,
    PlayerOut,
    PlayerPatch,
    PostMessageIn,
    PostMessageOut,
    RoundOut,
    StartRoundIn,
    TodayOut,
)

logging.basicConfig(level=logging.INFO)
STATIC = Path(__file__).parent / "static"
settings = get_settings()
limiter = Limiter(key_func=rate_limit_key)


@asynccontextmanager
async def lifespan(app: FastAPI):
    scheduler = None
    if settings.enable_scheduler:
        from .scheduler import start_scheduler

        scheduler = start_scheduler()
    yield
    if scheduler:
        scheduler.shutdown(wait=False)


app = FastAPI(title="Daily Translation", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, same_site="lax", https_only=False)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def llm_dep() -> HostLLM:
    try:
        return get_llm()
    except LLMError as e:
        raise HTTPException(503, str(e))


def settings_dep() -> Settings:
    return get_settings()


def _today_out(s: DailySentence) -> TodayOut:
    return TodayOut(
        id=s.id, language=s.language, language_name=language_name(s.language), level=s.level, date=s.date, text=s.text
    )


def _player_out(p: Player) -> PlayerOut:
    return PlayerOut(
        id=p.id,
        auth_id=p.auth_id,
        native_language=p.native_language,
        target_language=p.target_language,
        level=p.level,
        answers_mode=p.answers_mode,
    )


def _round_out(session: Session, rnd: Round) -> RoundOut:
    sentence = session.get(DailySentence, rnd.sentence_id)
    return RoundOut(
        id=rnd.id,
        status=rnd.status.value,
        attempts=rnd.attempts,
        started_at=rnd.started_at,
        completed_at=rnd.completed_at,
        sentence=_today_out(sentence),
        messages=[
            MessageOut(id=m.id, role=m.role.value, kind=m.kind.value, content=m.content, created_at=m.created_at)
            for m in round_messages(session, rnd.id)
        ],
    )


# ---------------------------------------------------------------- pages


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/health")
def health():
    return {"ok": True, "llm": settings.llm_provider}


@app.get("/api/languages")
def languages(s: Settings = Depends(settings_dep)):
    return {
        "languages": [{"code": c, "name": language_name(c)} for c in s.language_list],
        "levels": s.level_list,
        "nativeLanguages": [{"code": c, "name": n} for c, n in LANGUAGE_NAMES.items()],
    }


# ---------------------------------------------------------------- auth


@app.post("/auth/dev-login")
def dev_login(body: DevLoginIn, request: Request, session: Session = Depends(get_session)):
    if settings.auth_mode != "dev":
        raise HTTPException(404)
    player = get_or_create_player(session, f"dev:{body.email.strip().lower()}")
    request.session["player_id"] = player.id
    return _player_out(player)


@app.post("/auth/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}


# ---------------------------------------------------------------- game API


@app.get("/api/today", response_model=TodayOut)
def today(
    lang: str,
    level: int = 1,
    session: Session = Depends(get_session),
    llm: HostLLM = Depends(llm_dep),
    s: Settings = Depends(settings_dep),
):
    if lang not in s.language_list or level not in s.level_list:
        raise HTTPException(400, "That language or level isn't offered yet")
    return _today_out(get_or_create_sentence(session, llm, s, lang, level))


@app.post("/api/rounds", response_model=RoundOut)
def start_round(
    body: StartRoundIn, session: Session = Depends(get_session), player: Player = Depends(current_player)
):
    rnd = start_or_resume_round(session, player, body.sentence_id)
    return _round_out(session, rnd)


@app.get("/api/rounds/{round_id}", response_model=RoundOut)
def get_round(round_id: int, session: Session = Depends(get_session), player: Player = Depends(current_player)):
    return _round_out(session, get_player_round(session, player, round_id))


@app.post("/api/rounds/{round_id}/messages", response_model=PostMessageOut)
@limiter.limit(settings.rate_limit)
def send_message(
    request: Request,
    round_id: int,
    body: PostMessageIn,
    session: Session = Depends(get_session),
    player: Player = Depends(current_player),
    llm: HostLLM = Depends(llm_dep),
    s: Settings = Depends(settings_dep),
):
    rnd = get_player_round(session, player, round_id)
    try:
        reply, verdict = post_message(session, llm, s, player, rnd, body.text, body.kind)
    except LLMError as e:
        raise HTTPException(502, f"The host couldn't answer just now: {e}")
    return PostMessageOut(reply=reply, verdict=verdict, status=rnd.status.value)


@app.get("/api/players/me", response_model=PlayerOut)
def me(player: Player = Depends(current_player)):
    return _player_out(player)


@app.patch("/api/players/me", response_model=PlayerOut)
def update_me(
    body: PlayerPatch,
    session: Session = Depends(get_session),
    player: Player = Depends(current_player),
    s: Settings = Depends(settings_dep),
):
    if body.target_language is not None:
        if body.target_language not in s.language_list:
            raise HTTPException(400, "That language isn't offered yet")
        player.target_language = body.target_language
    if body.native_language is not None:
        player.native_language = body.native_language
    if body.level is not None:
        if body.level not in s.level_list:
            raise HTTPException(400, "That level isn't offered yet")
        player.level = body.level
    if body.answers_mode is not None:
        player.answers_mode = body.answers_mode
    session.add(player)
    session.commit()
    session.refresh(player)
    return _player_out(player)


# ---------------------------------------------------------------- internal


@app.post("/internal/daily-job", include_in_schema=False)
def daily_job_endpoint(
    x_internal_token: str = Header(default=""),
    session: Session = Depends(get_session),
    llm: HostLLM = Depends(llm_dep),
    s: Settings = Depends(settings_dep),
):
    """For running the daily job from cron or a scheduled container instead of APScheduler."""
    if not s.internal_job_token or not secrets.compare_digest(x_internal_token, s.internal_job_token):
        raise HTTPException(404)
    return {"sentences": run_daily_job(session, llm, s)}
