"""OpenID Connect client for the separate auth service, using Authlib.

Authlib does the protocol work: it reads the issuer's discovery document, makes the PKCE verifier and
S256 challenge, keeps state, nonce and verifier in the session between the redirect and the callback,
exchanges the code, and checks the ID token's signature (against the issuer's JWKS), issuer,
audience, expiry and nonce.
"""
from urllib.parse import urlencode

import httpx
from authlib.integrations.starlette_client import OAuth

from .config import Settings

CLIENT_NAME = "auth_service"


def build_oauth(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> OAuth:
    """`transport` lets tests swap in a fake identity provider."""
    client_kwargs: dict = {
        "scope": settings.oidc_scopes,
        "code_challenge_method": "S256",  # turns on PKCE
        "token_endpoint_auth_method": "client_secret_basic",
        "timeout": settings.oidc_timeout_seconds,
    }
    if transport is not None:
        client_kwargs["transport"] = transport
    oauth = OAuth()
    oauth.register(
        name=CLIENT_NAME,
        client_id=settings.oidc_client_id,
        client_secret=settings.oidc_client_secret,
        server_metadata_url=settings.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration",
        client_kwargs=client_kwargs,
    )
    return oauth


async def end_session_url(client, id_token: str, post_logout_redirect_uri: str, client_id: str) -> str | None:
    """RP-initiated logout: where to send the browser so the auth service's session ends too."""
    metadata = await client.load_server_metadata()
    endpoint = metadata.get("end_session_endpoint")
    if not endpoint:
        return None
    query = urlencode(
        {"id_token_hint": id_token, "post_logout_redirect_uri": post_logout_redirect_uri, "client_id": client_id}
    )
    return f"{endpoint}?{query}"
