"""Round trip through both running services: register, password sign-in, logout, emailed-link sign-in.

Start the auth service with its log going to $AUTH_LOG and the game with AUTH_MODE=oidc, then run:
    python scripts/e2e_signin.py
Uses a fresh email each run so it can be repeated against the same databases.
"""
import os, re, sys, time

import httpx
from urllib.parse import urljoin
A = os.environ.get("GAME_URL", "http://localhost:8000")
S = os.environ.get("AUTH_URL", "http://localhost:9000")
LOG = os.environ.get("AUTH_LOG", "auth-service.log")
c = httpx.Client(timeout=15, trust_env=False)
def csrf(html):
    return re.search(r'name="_csrf"[^>]*value="([^"]+)"', html).group(1)
def follow(r, until_host=None, max_hops=10):
    hops=[]
    while r.status_code in (301,302,303,307) and max_hops:
        loc = urljoin(str(r.url), r.headers["location"]); hops.append(loc)
        r = c.get(loc); max_hops -= 1
    return r, hops
def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg); 
    if not cond: sys.exit(1)

email, pw = f"e2e-{int(time.time())}@example.com", "correct horse battery"
# 1. start sign-in at the game
r = c.get(A + "/auth/login")
check(r.status_code == 302 and r.headers["location"].startswith(S + "/oauth2/authorize"), "game sends browser to auth service authorize")
check("code_challenge_method=S256" in r.headers["location"], "authorize request carries PKCE S256")
r, hops = follow(r)
check(str(r.url) == S + "/login", "auth service asks for sign-in")
# 2. register
r = c.get(S + "/register")
r = c.post(S + "/register", data={"_csrf": csrf(r.text), "email": email, "password": pw, "confirmPassword": pw})
check(r.status_code == 302 and r.headers["location"].endswith("/login?registered"), "registration accepted")
# 3. password sign-in, resumes the saved authorize request
r = c.get(S + "/login")
r = c.post(S + "/login", data={"_csrf": csrf(r.text), "username": email, "password": pw})
r, hops = follow(r)
check(any(h.startswith(A + "/auth/callback?code=") for h in hops), "auth service redirects back with a code")
check(str(r.url) == A + "/", "game finishes sign-in and lands on its home page")
me = c.get(A + "/api/players/me")
check(me.status_code == 200, "game session works: /api/players/me")
p = me.json(); print("   player:", {k: p.get(k) for k in ("id","authIssuer","authId","email","auth_issuer","auth_id")})
pid = p["id"]
# 4. logout ends both sessions
r = c.post(A + "/auth/logout")
lo = r.json(); check(lo.get("logoutUrl","").startswith(S), "logout returns the auth service end-session URL")
r, hops = follow(c.get(lo["logoutUrl"]))
check(str(r.url) == A + "/", "end-session returns to the game")
check(c.get(A + "/api/players/me").status_code == 401, "game session cleared")
r = c.get(S + "/"); check(r.status_code == 302 and "/login" in r.headers["location"], "auth service session ended")
# 5. sign in again with the emailed link, same player
r, _ = follow(c.get(A + "/auth/login"))
r = c.post(S + "/ott/generate", data={"_csrf": csrf(r.text), "username": email})
check(r.headers.get("location","").endswith("/ott/sent"), "emailed link requested")
time.sleep(0.5)
links = re.findall(r'(http://\S*/login/ott\?token=[\w-]+)', open(LOG).read())
check(len(links) > 0, "link written to the auth service log")
tok = links[-1].split("token=")[1]
r = c.get(S + "/login/ott?token=" + tok)
page = r.text
r = c.post(S + "/login/ott", data={"_csrf": csrf(page), "token": tok}) if r.status_code == 200 else r
r, hops = follow(r)
check(str(r.url) == A + "/", "emailed-link sign-in completes the round trip")
check(c.get(A + "/api/players/me").json()["id"] == pid, "same player as the password sign-in")
print("E2E_OK")
