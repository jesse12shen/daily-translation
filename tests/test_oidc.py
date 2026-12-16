"""Sign-in through the Spring auth service, tested against a fake OpenID Connect provider.

The fake provider stands in for auth-service: it serves discovery and JWKS, hands out codes, checks
the PKCE verifier at the token endpoint and signs ID tokens. Authlib runs for real against it.
"""
import base64
import hashlib
import secrets
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from joserfc import jwt
from joserfc.jwk import KeySet, RSAKey
from sqlmodel import Session

from app.auth import get_or_create_player
from app.config import Settings
from app.main import app, oauth_dep, settings_dep
from app.oidc import CLIENT_NAME, build_oauth

ISSUER = "https://auth.test"
CLIENT_ID = "daily-translation"
CLIENT_SECRET = "test-client-secret"


def _new_key(kid: str = "k1") -> RSAKey:
    return RSAKey.generate_key(2048, parameters={"kid": kid, "use": "sig", "alg": "RS256"})


class FakeProvider:
    def __init__(self):
        self.key = _new_key()
        self.signing_key = self.key  # tests swap this to forge a signature
        self.codes: dict[str, dict] = {}
        self.claim_overrides: dict = {}
        self.token_requests: list[dict] = []
        self.down = False

    def metadata(self) -> dict:
        return {
            "issuer": ISSUER,
            "authorization_endpoint": f"{ISSUER}/oauth2/authorize",
            "token_endpoint": f"{ISSUER}/oauth2/token",
            "jwks_uri": f"{ISSUER}/oauth2/jwks",
            "end_session_endpoint": f"{ISSUER}/connect/logout",
            "response_types_supported": ["code"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "code_challenge_methods_supported": ["S256"],
        }

    def approve(self, authorize_url: str, sub: str, email: str) -> dict:
        """What the auth service does after the person signs in: issue a code for the callback."""
        q = {k: v[0] for k, v in parse_qs(urlparse(authorize_url).query).items()}
        assert q["response_type"] == "code" and q["client_id"] == CLIENT_ID
        code = secrets.token_urlsafe(16)
        self.codes[code] = {**q, "sub": sub, "email": email}
        return {"code": code, "state": q["state"]}

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("auth service is down", request=request)
        url = str(request.url)
        if url == f"{ISSUER}/.well-known/openid-configuration":
            return httpx.Response(200, json=self.metadata())
        if url == f"{ISSUER}/oauth2/jwks":
            return httpx.Response(200, json=KeySet([self.key]).as_dict(private=False))
        if url == f"{ISSUER}/oauth2/token" and request.method == "POST":
            return self._token(request)
        return httpx.Response(404)

    def _token(self, request: httpx.Request) -> httpx.Response:
        expected = "Basic " + base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
        if request.headers.get("authorization") != expected:
            return httpx.Response(401, json={"error": "invalid_client"})
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.token_requests.append(form)
        entry = self.codes.pop(form.get("code", ""), None)
        if entry is None or form.get("redirect_uri") != entry["redirect_uri"]:
            return httpx.Response(400, json={"error": "invalid_grant"})
        verifier = form.get("code_verifier", "")
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        if challenge != entry["code_challenge"]:
            return httpx.Response(400, json={"error": "invalid_grant", "error_description": "PKCE check failed"})
        now = int(time.time())
        claims = {
            "iss": ISSUER, "sub": entry["sub"], "aud": CLIENT_ID, "iat": now, "exp": now + 300,
            "nonce": entry["nonce"], "email": entry["email"], "email_verified": False,
        }
        claims.update(self.claim_overrides)
        id_token = jwt.encode({"alg": "RS256", "kid": self.signing_key.kid}, claims, self.signing_key)
        return httpx.Response(200, json={
            "access_token": "opaque-access-token", "token_type": "Bearer", "expires_in": 300,
            "scope": "openid profile email", "id_token": id_token,
        })


@pytest.fixture
def provider():
    return FakeProvider()


@pytest.fixture
def oidc(client, provider):
    """The app in OIDC mode, talking to the fake provider."""
    settings = Settings(
        auth_mode="oidc", oidc_issuer=ISSUER, oidc_client_id=CLIENT_ID, oidc_client_secret=CLIENT_SECRET,
        database_url="sqlite://", llm_provider="fake", enable_scheduler=False, languages="zh,es", levels="1",
    )
    oauth = build_oauth(settings, transport=httpx.MockTransport(provider.handler))
    app.dependency_overrides[settings_dep] = lambda: settings
    app.dependency_overrides[oauth_dep] = lambda: oauth.create_client(CLIENT_NAME)
    return client


def start_login(client) -> str:
    r = client.get("/auth/login", follow_redirects=False)
    assert r.status_code == 302, r.text
    return r.headers["location"]


def sign_in(client, provider, sub="acct-1", email="player@example.com"):
    params = provider.approve(start_login(client), sub, email)
    return client.get("/auth/callback", params=params, follow_redirects=False)


def test_auth_config_reports_mode(client, oidc):
    assert oidc.get("/auth/config").json() == {"mode": "oidc"}


def test_login_redirect_uses_pkce_nonce_and_state(oidc, provider):
    location = start_login(oidc)
    assert location.startswith(f"{ISSUER}/oauth2/authorize?")
    q = {k: v[0] for k, v in parse_qs(urlparse(location).query).items()}
    assert q["code_challenge_method"] == "S256"
    assert len(q["code_challenge"]) == 43  # base64url SHA-256
    assert q["nonce"] and q["state"]
    assert q["redirect_uri"] == "http://testserver/auth/callback"
    assert "openid" in q["scope"].split()


def test_sign_in_creates_player_matched_on_issuer_and_subject(oidc, provider):
    r = sign_in(oidc, provider)
    assert r.status_code == 303 and r.headers["location"] == "/"
    me = oidc.get("/api/players/me").json()
    assert me["authIssuer"] == ISSUER and me["authId"] == "acct-1" and me["email"] == "player@example.com"
    # The token request carried the PKCE verifier (the provider rejects it otherwise).
    assert provider.token_requests[-1]["code_verifier"]

    # Same subject with a changed email is the same player; the email just updates.
    oidc.post("/auth/logout")
    sign_in(oidc, provider, email="new@example.com")
    again = oidc.get("/api/players/me").json()
    assert again["id"] == me["id"] and again["email"] == "new@example.com"

    # A different subject is a different player, even with the same email.
    oidc.post("/auth/logout")
    sign_in(oidc, provider, sub="acct-2", email="new@example.com")
    assert oidc.get("/api/players/me").json()["id"] != me["id"]


def test_same_subject_from_another_issuer_is_another_player(engine):
    with Session(engine) as s:
        a = get_or_create_player(s, ISSUER, "same-sub")
        b = get_or_create_player(s, "dev", "same-sub")
        assert a.id != b.id
        assert get_or_create_player(s, ISSUER, "same-sub").id == a.id


def test_signed_in_player_can_play(oidc, provider):
    sign_in(oidc, provider)
    today = oidc.get("/api/today", params={"lang": "zh"}).json()
    assert oidc.post("/api/rounds", json={"sentenceId": today["id"]}).status_code == 200


@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": "some-other-app"},
        {"iss": "https://evil.test"},
        {"exp": int(time.time()) - 3600},
        {"nonce": "not-the-nonce-we-sent"},
    ],
    ids=["wrong-audience", "wrong-issuer", "expired", "wrong-nonce"],
)
def test_bad_id_token_is_rejected(oidc, provider, overrides):
    provider.claim_overrides = overrides
    r = sign_in(oidc, provider)
    assert r.status_code == 303 and r.headers["location"] == "/?signin_error=failed"
    assert oidc.get("/api/players/me").status_code == 401


def test_forged_signature_is_rejected(oidc, provider):
    provider.signing_key = _new_key(kid="k1")  # same kid, different key
    r = sign_in(oidc, provider)
    assert r.headers["location"] == "/?signin_error=failed"
    assert oidc.get("/api/players/me").status_code == 401


def test_state_must_match(oidc, provider):
    params = provider.approve(start_login(oidc), "acct-1", "p@example.com")
    r = oidc.get("/auth/callback", params={**params, "state": "forged"}, follow_redirects=False)
    assert r.headers["location"] == "/?signin_error=failed"
    assert oidc.get("/api/players/me").status_code == 401


def test_callback_cannot_be_replayed(oidc, provider):
    params = provider.approve(start_login(oidc), "acct-1", "p@example.com")
    assert oidc.get("/auth/callback", params=params, follow_redirects=False).headers["location"] == "/"
    oidc.post("/auth/logout")
    r = oidc.get("/auth/callback", params=params, follow_redirects=False)
    assert r.headers["location"] == "/?signin_error=failed"
    assert oidc.get("/api/players/me").status_code == 401


def test_cancelled_at_auth_service(oidc, provider):
    start_login(oidc)
    r = oidc.get("/auth/callback", params={"error": "access_denied", "state": "x"}, follow_redirects=False)
    assert r.headers["location"] == "/?signin_error=cancelled"


def test_logout_also_ends_auth_service_session(oidc, provider):
    sign_in(oidc, provider)
    r = oidc.post("/auth/logout").json()
    url = urlparse(r["logoutUrl"])
    assert f"{url.scheme}://{url.netloc}{url.path}" == f"{ISSUER}/connect/logout"
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert q["post_logout_redirect_uri"] == "http://testserver/"
    assert q["client_id"] == CLIENT_ID
    jwt.decode(q["id_token_hint"], KeySet([provider.key]))  # it's the ID token we were given
    assert oidc.get("/api/players/me").status_code == 401


def test_auth_service_down_gives_clear_error(oidc, provider):
    provider.down = True
    r = oidc.get("/auth/login", follow_redirects=False)
    assert r.status_code == 503


def test_dev_login_is_off_in_oidc_mode(oidc):
    assert oidc.post("/auth/dev-login", json={"email": "a@example.com"}).status_code == 404


def test_oidc_routes_are_off_in_dev_mode(client):
    assert client.get("/auth/config").json() == {"mode": "dev"}
    assert client.get("/auth/login", follow_redirects=False).status_code == 404
    assert client.get("/auth/callback", params={"code": "x", "state": "y"}).status_code == 404


def test_dev_login_uses_dev_issuer(signed_in):
    me = signed_in.get("/api/players/me").json()
    assert me["authIssuer"] == "dev" and me["authId"] == "player@example.com"
    assert signed_in.post("/auth/logout").json() == {"ok": True}
