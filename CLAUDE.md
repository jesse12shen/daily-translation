# CLAUDE.md

Notes for Claude (and anyone else) working on this repo.

## What this is
A daily language-learning game: one shared sentence per language per day, the player translates it, an LLM host grades and coaches. Learning and completion, never points. Answers are withheld unless the player turns on answers mode.

## Run and test
```bash
(cd auth-service && mvn spring-boot:run)   # sign-in service, http://localhost:9000
pip install -r requirements-dev.txt
cp .env.example .env        # SQLite + fake LLM + AUTH_MODE=oidc against localhost:9000
alembic upgrade head
uvicorn app.main:app --reload   # http://localhost:8000, API docs at /docs
pytest                          # must pass before every push
(cd auth-service && mvn test)   # must pass before every push
```
With both running, `AUTH_LOG=<auth log> python scripts/e2e_signin.py` checks the full sign-in round trip.

## Layout
- `app/main.py` routes; `app/game.py` game logic; `app/llm.py` the single LLM abstraction (`FakeLLM`, `OpenAICompatibleLLM`)
- `app/models.py` SQLModel tables; `alembic/versions/` migrations
- `app/prompts/game_prompt.md` host rules (Jesse's), `app_context.md` web-app rules and JSON contract, `sentence_prompt.md`
- `app/static/` the webpage (plain HTML/CSS/JS, no build step)
- `app/oidc.py` OIDC client for the auth service; `app/auth.py` player lookup by issuer + subject and `current_player`
- `auth-service/` Spring Boot 4 / Spring Security 7 sign-in service and OIDC provider (Java 21, Maven), see its README
- `tests/` pytest, run against in-memory SQLite and the fake LLM; `tests/test_oidc.py` fakes the auth service with signed tokens

## Conventions
- Never commit secrets. API keys live only in env vars (`.env` is gitignored); the browser never talks to the LLM.
- Keep `/api/today` free of the reference translation and notes.
- The server, not the model's prose, decides completion: a round completes only on verdict `correct` for an attempt.
- Every model change gets an Alembic migration: `alembic revision --autogenerate -m "..."`, then review it and run `alembic check`.
- Add or update tests with each behavior change; tests use `LLM_PROVIDER=fake`.
- Wire format is camelCase (Pydantic aliases); Python stays snake_case.
- Security lives in the auth service: passwords, passkeys, sign-in links and tokens never touch this app. This app identifies players only by (`auth_issuer`, `auth_id`), never by email.
- Every OIDC setting is config (`OIDC_*`, and env vars in `auth-service/src/main/resources/application.yml`). The client secret and the auth service's `data/jwk.json` signing key are secrets.
- Auth service schema changes get a new Flyway migration in `auth-service/src/main/resources/db/migration/`.

## Current choices (see README for why)
Midnight UTC reset for everyone, one level per language, strictly one sentence a day, sign-in through the Spring auth service (dev email sign-in kept for tests via `AUTH_MODE=dev`), sync endpoints with sync httpx.
