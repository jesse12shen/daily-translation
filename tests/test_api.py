from datetime import timedelta

from sqlmodel import Session

from app.config import get_settings
from app.game import get_or_create_sentence, is_near_duplicate, run_daily_job, today_utc
from app.llm import FakeLLM, _extract_json


def start_round(client, lang="zh"):
    today = client.get(f"/api/today?lang={lang}&level=1").json()
    return client.post("/api/rounds", json={"sentenceId": today["id"]}).json()


def test_today_hides_reference_translation(client):
    r = client.get("/api/today?lang=zh&level=1")
    assert r.status_code == 200
    body = r.json()
    assert body["text"]
    assert "referenceTranslation" not in body and "notes" not in body
    # Same sentence for everyone on the same day.
    assert client.get("/api/today?lang=zh&level=1").json()["id"] == body["id"]


def test_today_rejects_unknown_language(client):
    assert client.get("/api/today?lang=xx&level=1").status_code == 400


def test_chat_requires_sign_in(client):
    assert client.get("/api/players/me").status_code == 401
    today = client.get("/api/today?lang=zh&level=1").json()
    assert client.post("/api/rounds", json={"sentenceId": today["id"]}).status_code == 401


def test_start_round_is_idempotent(signed_in):
    a = start_round(signed_in)
    b = start_round(signed_in)
    assert a["id"] == b["id"]
    assert a["status"] == "in_progress"


def test_partial_then_correct_completes_round(signed_in):
    rnd = start_round(signed_in)
    r = signed_in.post(f"/api/rounds/{rnd['id']}/messages", json={"text": "I drink", "kind": "attempt"})
    assert r.status_code == 200
    assert r.json()["verdict"] == "partial"
    assert r.json()["status"] == "in_progress"

    good = "Every morning I drink a cup of hot coffee, then take the bus to work."
    r = signed_in.post(f"/api/rounds/{rnd['id']}/messages", json={"text": good, "kind": "attempt"})
    assert r.json()["verdict"] == "correct"
    assert r.json()["status"] == "complete"

    detail = signed_in.get(f"/api/rounds/{rnd['id']}").json()
    assert detail["attempts"] == 2
    assert [m["role"] for m in detail["messages"]] == ["player", "host", "player", "host"]

    # No more attempts once complete, but questions are still fine.
    assert signed_in.post(f"/api/rounds/{rnd['id']}/messages", json={"text": good}).status_code == 409
    q = signed_in.post(f"/api/rounds/{rnd['id']}/messages", json={"text": "What is 杯?", "kind": "question"})
    assert q.status_code == 200 and q.json()["verdict"] == "question"


def test_answers_mode_off_by_default_and_toggles(signed_in):
    me = signed_in.get("/api/players/me").json()
    assert me["answersMode"] is False
    rnd = start_round(signed_in)
    off = signed_in.post(f"/api/rounds/{rnd['id']}/messages", json={"text": "translation?", "kind": "question"})
    assert "Every morning" not in off.json()["reply"]

    me = signed_in.patch("/api/players/me", json={"answersMode": True}).json()
    assert me["answersMode"] is True
    on = signed_in.post(f"/api/rounds/{rnd['id']}/messages", json={"text": "translation?", "kind": "question"})
    assert "Every morning" in on.json()["reply"]


def test_patch_rejects_unoffered_language(signed_in):
    assert signed_in.patch("/api/players/me", json={"targetLanguage": "xx"}).status_code == 400
    assert signed_in.patch("/api/players/me", json={"targetLanguage": "es"}).json()["targetLanguage"] == "es"


def test_message_length_and_round_caps(signed_in):
    rnd = start_round(signed_in)
    url = f"/api/rounds/{rnd['id']}/messages"
    assert signed_in.post(url, json={"text": "x" * 501}).status_code == 422
    for _ in range(4):  # MAX_MESSAGES_PER_ROUND=4 in tests
        assert signed_in.post(url, json={"text": "nope", "kind": "attempt"}).status_code == 200
    assert signed_in.post(url, json={"text": "nope", "kind": "attempt"}).status_code == 429


def test_players_cannot_see_each_others_rounds(client):
    client.post("/auth/dev-login", json={"email": "a@example.com"})
    rnd = start_round(client)
    client.post("/auth/logout")
    client.post("/auth/dev-login", json={"email": "b@example.com"})
    assert client.get(f"/api/rounds/{rnd['id']}").status_code == 404


def test_daily_job_endpoint_needs_token(client):
    assert client.post("/internal/daily-job").status_code == 404
    r = client.post("/internal/daily-job", headers={"X-Internal-Token": "job-token"})
    assert r.status_code == 200 and r.json()["sentences"] == 2  # zh and es, level 1


def test_daily_job_avoids_repeats(engine):
    settings = get_settings()
    llm = FakeLLM()
    with Session(engine) as s:
        d0 = today_utc()
        texts = [get_or_create_sentence(s, llm, settings, "zh", 1, d0 + timedelta(days=i)).text for i in range(3)]
        assert len(set(texts)) == 3
        assert run_daily_job(s, llm, settings, d0) == 2


def test_near_duplicate_and_json_extraction():
    assert is_near_duplicate("我每天早上喝咖啡。", ["我每天早上喝咖啡！"])
    assert not is_near_duplicate("周末去公园。", ["我每天早上喝咖啡。"])
    assert _extract_json('```json\n{"verdict": "correct", "reply": "ok"}\n```')["verdict"] == "correct"
    assert _extract_json('Sure! {"a": 1} hope that helps')["a"] == 1


def test_index_page_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "Daily Translation" in r.text


def test_openai_compatible_client_parses_json_and_retries(monkeypatch):
    import httpx

    from app.config import Settings
    from app.llm import FeedbackContext, OpenAICompatibleLLM

    replies = iter(["not json at all", '{"verdict": "correct", "reply": "Nice!"}'])
    sent = []

    def fake_post(url, headers, json, timeout):
        sent.append((url, headers, json))
        body = {"choices": [{"message": {"content": next(replies)}}], "usage": {"prompt_tokens": 10, "completion_tokens": 3}}
        return httpx.Response(200, json=body)

    monkeypatch.setattr(httpx, "post", fake_post)
    llm = OpenAICompatibleLLM(Settings(llm_provider="openai_compatible", llm_api_key="k", llm_model="m"))
    ctx = FeedbackContext("zh", "en", False, "你好", "Hello", "", [], "Hello", "attempt")
    fb, usage = llm.give_feedback(ctx)
    assert fb.verdict == "correct" and usage.prompt_tokens == 10
    assert len(sent) == 2  # retried once after bad JSON
    url, headers, payload = sent[0]
    assert url.endswith("/chat/completions") and headers["Authorization"] == "Bearer k"
    assert payload["model"] == "m"
    system = payload["messages"][0]["content"]
    assert "Answers mode is currently OFF" in system and "Hello" in system
