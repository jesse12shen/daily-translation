# CLAUDE.md

Notes for Claude (and anyone else) working on this repo.

## What this is
A daily language-learning game: one shared sentence per language per day, the player translates it, an LLM host grades and coaches. Learning and completion, never points. Answers are withheld unless the player turns on answers mode.

## Run and test
```bash
pip install -r requirements-dev.txt
cp .env.example .env        # SQLite + fake LLM + AUTH_MODE=oidc against an auth service at localhost:9000
alembic upgrade head
uvicorn app.main:app --reload   # http://localhost:8000, API docs at /docs
pytest                          # must pass before every push
```
The tests never need the auth service. Signing in through the browser does; README "What the auth service must provide" is the contract.

## Layout
- `app/main.py` routes; `app/game.py` game logic; `app/llm.py` the single LLM abstraction (`FakeLLM`, `OpenAICompatibleLLM`)
- `app/models.py` SQLModel tables; `alembic/versions/` migrations
- `app/prompts/game_prompt.md` host rules (Jesse's), `app_context.md` web-app rules and JSON contract, `sentence_prompt.md`
- `app/static/` the webpage (plain HTML/CSS/JS, no build step)
- `app/oidc.py` OIDC client for the auth service; `app/auth.py` player lookup by issuer + subject and `current_player`
- `tests/` pytest, run against in-memory SQLite and the fake LLM; `tests/test_oidc.py` fakes the auth service with signed tokens

## Conventions
- Never commit secrets. API keys live only in env vars (`.env` is gitignored); the browser never talks to the LLM.
- Keep `/api/today` free of the reference translation and notes.
- The server, not the model's prose, decides completion: a round completes only on verdict `correct` for an attempt.
- Every model change gets an Alembic migration: `alembic revision --autogenerate -m "..."`, then review it and run `alembic check`.
- Add or update tests with each behavior change; tests use `LLM_PROVIDER=fake`.
- Wire format is camelCase (Pydantic aliases); Python stays snake_case.
- Security lives in the separate auth service (Jesse is building it with Spring Security): passwords and other credentials never touch this app. This app identifies players only by (`auth_issuer`, `auth_id`), never by email.
- Every OIDC setting is config (`OIDC_*`). The client secret is a secret.
- If the auth service contract changes, update the README section and `tests/test_oidc.py`'s fake provider together.

## Current choices (see README for why)
Midnight UTC reset for everyone, one level per language, strictly one sentence a day, sign-in through a separate OIDC auth service (dev email sign-in kept for tests via `AUTH_MODE=dev`), sync endpoints with sync httpx.
