"""Who is signed in.

Signing people in is the Spring auth service's job (auth-service/): it owns passwords, passkeys,
emailed sign-in links and the account store. This app only:
- sends the browser there (OpenID Connect authorization code flow with PKCE, see oidc.py),
- checks the ID token it gets back, and
- keeps its own signed session cookie holding the player id.

Players are matched on the token's issuer and subject ("iss" + "sub"), never on email.
The dev email sign-in (AUTH_MODE=dev) is still here for tests and local runs without the auth service.
"""
from fastapi import Depends, HTTPException, Request
from sqlmodel import Session, select

from .db import get_session
from .models import Player

DEV_ISSUER = "dev"


def current_player(request: Request, session: Session = Depends(get_session)) -> Player:
    player_id = request.session.get("player_id")
    player = session.get(Player, player_id) if player_id else None
    if not player:
        raise HTTPException(401, "Sign in first")
    return player


def get_or_create_player(session: Session, issuer: str, subject: str, email: str | None = None) -> Player:
    player = session.exec(
        select(Player).where(Player.auth_issuer == issuer, Player.auth_id == subject)
    ).first()
    if player:
        if email and player.email != email:
            player.email = email  # keep the display email current; matching never uses it
            session.add(player)
            session.commit()
            session.refresh(player)
        return player
    player = Player(auth_issuer=issuer, auth_id=subject, email=email)
    session.add(player)
    session.commit()
    session.refresh(player)
    return player


def sign_in(request: Request, player: Player, id_token: str | None = None) -> None:
    """Start a fresh session for this player. The id_token is kept only as the hint for signing out."""
    request.session.clear()
    request.session["player_id"] = player.id
    if id_token:
        request.session["id_token"] = id_token


def rate_limit_key(request: Request) -> str:
    """slowapi key: per player when signed in, else per IP."""
    player_id = request.session.get("player_id") if "session" in request.scope else None
    if player_id:
        return f"player:{player_id}"
    return f"ip:{request.client.host if request.client else 'unknown'}"
