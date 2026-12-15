import os

# Settings are read at import time, so set them before importing the app.
os.environ.update(
    DATABASE_URL="sqlite://",
    LLM_PROVIDER="fake",
    AUTH_MODE="dev",
    ENABLE_SCHEDULER="false",
    LANGUAGES="zh,es",
    LEVELS="1",
    SECRET_KEY="test-secret",
    INTERNAL_JOB_TOKEN="job-token",
    MAX_MESSAGES_PER_ROUND="4",
    RATE_LIMIT="1000/minute",
)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine  # noqa: E402

from app.db import get_session  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture
def engine():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def client(engine):
    def override():
        with Session(engine) as s:
            yield s

    app.dependency_overrides[get_session] = override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def signed_in(client):
    r = client.post("/auth/dev-login", json={"email": "Player@Example.com"})
    assert r.status_code == 200
    return client
