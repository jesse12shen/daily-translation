"""Sign-in. The design calls for magic link or Google; for now there's a dev-only email sign-in
(AUTH_MODE=dev) that sets a signed session cookie. Swap in a real provider before going public."""
from fastapi import Depends, HTTPException, Request
from sqlmodel import Session, select

from .db import get_session
from .models import Player


def current_player(request: Request, session: Session = Depends(get_session)) -> Player:
    player_id = request.session.get("player_id")
    player = session.get(Player, player_id) if player_id else None
    if not player:
        raise HTTPException(401, "Sign in first")
    return player


def get_or_create_player(session: Session, auth_id: str) -> Player:
    player = session.exec(select(Player).where(Player.auth_id == auth_id)).first()
    if player:
        return player
    player = Player(auth_id=auth_id)
    session.add(player)
    session.commit()
    session.refresh(player)
    return player


def rate_limit_key(request: Request) -> str:
    """slowapi key: per player when signed in, else per IP."""
    player_id = request.session.get("player_id") if "session" in request.scope else None
    if player_id:
        return f"player:{player_id}"
    return f"ip:{request.client.host if request.client else 'unknown'}"
