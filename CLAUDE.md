# CLAUDE.md

Notes for Claude (and anyone else) working on this repo.

## What this is
A daily language-learning game: one shared sentence per language per day, the player translates it, an LLM host grades and coaches. Learning and completion, never points. Answers are withheld unless the player turns on answers mode.

## Run and test
```bash
pip install -r requirements-dev.txt
cp .env.example .env        # SQLite + fake LLM by default, no API key needed
alembic upgrade head
uvicorn app.main:app --reload   # http://localhost:8000, API docs at /docs
pytest                          # must pass before every push
```

## Layout
- `app/main.py` routes; `app/game.py` game logic; `app/llm.py` the single LLM abstraction (`FakeLLM`, `OpenAICompatibleLLM`)
- `app/models.py` SQLModel tables; `alembic/versions/` migrations
- `app/prompts/game_prompt.md` host rules (Jesse's), `app_context.md` web-app rules and JSON contract, `sentence_prompt.md`
- `app/static/` the webpage (plain HTML/CSS/JS, no build step)
- `tests/` pytest, run against in-memory SQLite and the fake LLM

## Conventions
- Never commit secrets. API keys live only in env vars (`.env` is gitignored); the browser never talks to the LLM.
- Keep `/api/today` free of the reference translation and notes.
- The server, not the model's prose, decides completion: a round completes only on verdict `correct` for an attempt.
- Every model change gets an Alembic migration: `alembic revision --autogenerate -m "..."`, then review it and run `alembic check`.
- Add or update tests with each behavior change; tests use `LLM_PROVIDER=fake`.
- Wire format is camelCase (Pydantic aliases); Python stays snake_case.

## Current choices (see README for why)
Midnight UTC reset for everyone, one level per language, strictly one sentence a day, dev-only email sign-in (real sign-in still to do), sync endpoints with sync httpx.
