import logging
import secrets
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

import httpx
from authlib.integrations.starlette_client import OAuthError
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, RedirectResponse
from joserfc.errors import JoseError
from fastapi.staticfiles import StaticFiles
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlmodel import Session
from starlette.middleware.sessions import SessionMiddleware

from .auth import DEV_ISSUER, current_player, get_or_create_player, rate_limit_key, sign_in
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
from .oidc import CLIENT_NAME, build_oauth, end_session_url
from .schemas import (
    AuthConfigOut,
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
log = logging.getLogger(__name__)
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


@lru_cache
def _oauth():
    return build_oauth(get_settings())


def oauth_dep():
    """The OpenID Connect client for the Spring auth service. Tests override this with a fake provider."""
    return _oauth().create_client(CLIENT_NAME)


def _today_out(s: DailySentence) -> TodayOut:
    return TodayOut(
        id=s.id, language=s.language, language_name=language_name(s.language), level=s.level, date=s.date, text=s.text
    )


def _player_out(p: Player) -> PlayerOut:
    return PlayerOut(
        id=p.id,
        auth_issuer=p.auth_issuer,
        auth_id=p.auth_id,
        email=p.email,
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


@app.get("/auth/config", response_model=AuthConfigOut)
def auth_config(s: Settings = Depends(settings_dep)):
    """Tells the webpage which sign-in to show."""
    return AuthConfigOut(mode=s.auth_mode)


@app.get("/auth/login")
async def oidc_login(request: Request, s: Settings = Depends(settings_dep), client=Depends(oauth_dep)):
    """Send the browser to the auth service to sign in (authorization code flow with PKCE)."""
    if s.auth_mode != "oidc":
        raise HTTPException(404)
    redirect_uri = s.oidc_redirect_uri or str(request.url_for("oidc_callback"))
    try:
        return await client.authorize_redirect(request, redirect_uri)
    except (httpx.HTTPError, OAuthError) as e:
        log.warning("Couldn't reach the auth service at %s: %s", s.oidc_issuer, e)
        raise HTTPException(503, "Sign-in is unavailable right now. Try again in a minute.")


@app.get("/auth/callback")
async def oidc_callback(
    request: Request,
    s: Settings = Depends(settings_dep),
    client=Depends(oauth_dep),
    session: Session = Depends(get_session),
):
    """The auth service sends the browser back here with a code. Exchange it and check the ID token."""
    if s.auth_mode != "oidc":
        raise HTTPException(404)
    if "error" in request.query_params:  # e.g. the person cancelled at the auth service
        return RedirectResponse("/?signin_error=cancelled", status_code=303)
    try:
        # Checks state, then (with the PKCE verifier) swaps the code for tokens, then verifies the ID
        # token's signature against the issuer's JWKS plus its iss, aud, exp and nonce.
        token = await client.authorize_access_token(request)
    except (OAuthError, JoseError, httpx.HTTPError, ValueError) as e:
        log.warning("Sign-in callback rejected: %s", e)
        return RedirectResponse("/?signin_error=failed", status_code=303)
    claims = token.get("userinfo") or {}
    if claims.get("iss") != s.oidc_issuer or not claims.get("sub"):
        log.warning("ID token from unexpected issuer %r", claims.get("iss"))
        return RedirectResponse("/?signin_error=failed", status_code=303)
    player = await run_in_threadpool(get_or_create_player, session, claims["iss"], claims["sub"], claims.get("email"))
    sign_in(request, player, token.get("id_token"))
    return RedirectResponse("/", status_code=303)


@app.post("/auth/dev-login")
def dev_login(
    body: DevLoginIn, request: Request, session: Session = Depends(get_session), s: Settings = Depends(settings_dep)
):
    """Email-only sign-in for tests and local runs without the auth service. Off unless AUTH_MODE=dev."""
    if s.auth_mode != "dev":
        raise HTTPException(404)
    email = body.email.strip().lower()
    player = get_or_create_player(session, DEV_ISSUER, email, email)
    sign_in(request, player)
    return _player_out(player)


@app.post("/auth/logout")
async def logout(request: Request, s: Settings = Depends(settings_dep), client=Depends(oauth_dep)):
    """Ends this app's session. In OIDC mode it also returns the auth service's logout URL, so the
    webpage can end that session too (otherwise the next "Sign in" would skip the password)."""
    id_token = request.session.get("id_token")
    request.session.clear()
    out: dict = {"ok": True}
    if s.auth_mode == "oidc" and id_token:
        post_logout = s.oidc_post_logout_redirect_uri or str(request.url_for("index"))
        try:
            url = await end_session_url(client, id_token, post_logout, s.oidc_client_id)
        except (httpx.HTTPError, OAuthError) as e:
            log.warning("Couldn't reach the auth service to sign out there: %s", e)
            url = None
        if url:
            out["logoutUrl"] = url
    return out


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
