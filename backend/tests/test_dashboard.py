import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app import auth, db
from app.main import app
from tests.test_chat import ask


def test_only_admins_see_the_dashboard(login):
    paths = ["overview", "conversations", "conversations/00000000-0000-0000-0000-000000000000"]
    assert [login().get(f"/api/analytics/{p}").status_code for p in paths] == [403] * 3
    assert login().post("/api/analytics/refresh").status_code == 403
    assert [login("admin").get(f"/api/analytics/{p}").status_code for p in paths] == [200, 200, 404]


def test_feedback_is_saved_without_gemini_and_can_change(gemini, login):
    client = login()
    gemini.text("Hello!")
    message = ask(client, "hi").json()
    for rating in ("happy", "not_happy"):
        assert client.post("/api/feedback", json={"message_id": message["message"]["id"], "rating": rating}).json() == {"rating": rating}
    assert client.post("/api/feedback", json={"message_id": message["message"]["id"], "rating": "great"}).status_code == 422
    assert client.get(f"/api/conversations/{message['conversation_id']}").json()["messages"][1]["rating"] == "not_happy"
    assert len(gemini.calls) == 1


def test_sentiment_skips_rated_and_unchanged_conversations(gemini, login):
    client, admin = login(), login("admin")
    for _ in range(2):
        gemini.text("Hello!")
    rated, unrated = ask(client, "hi").json(), ask(client, "this is bad").json()
    client.post("/api/feedback", json={"message_id": rated["message"]["id"], "rating": "happy"})

    gemini.text('{"sentiment": "not_happy", "reason": "User complained"}')
    assert admin.post("/api/analytics/refresh").json() == {"evaluated": 1, "remaining": 0}
    assert admin.post("/api/analytics/refresh").json() == {"evaluated": 0, "remaining": 0}

    gemini.text("Sorry!")
    ask(client, "ok thanks", unrated["conversation_id"])
    gemini.text('{"sentiment": "neutral", "reason": "Mixed"}')
    assert admin.post("/api/analytics/refresh").json()["evaluated"] == 1

    data = admin.get("/api/analytics/overview").json()
    assert data["human_feedback"] == [{"sentiment": "happy", "count": 1}]
    assert data["ai_sentiment"] == [{"sentiment": "neutral", "count": 1}]
    assert data["totals"]["conversations"] == 2 and data["totals"]["questions"] == 3
    assert {s["stage"] for s in data["stages"]} == {"tool_selection", "sentiment"}
    listed = {c["id"]: (c["sentiment"], c["source"]) for c in admin.get("/api/analytics/conversations").json()}
    assert listed == {rated["conversation_id"]: ("happy", "human"), unrated["conversation_id"]: ("neutral", "ai")}

    # A later human rating replaces the AI result everywhere.
    client.post("/api/feedback", json={"message_id": unrated["message"]["id"], "rating": "not_happy"})
    assert admin.get("/api/analytics/overview").json()["ai_sentiment"] == []
    detail = admin.get(f"/api/analytics/conversations/{unrated['conversation_id']}").json()
    assert len(detail["messages"]) == 4 and detail["usage"]["input_tokens"] == 4000
    # Dashboard work must not use up the user's own allowance.
    assert db.row("select count(*)::int as n from call_logs where stage = 'sentiment' and user_id is not null")["n"] == 0


def test_login_tokens(monkeypatch):
    key, other = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())

    class Keys:
        def get_signing_key_from_jwt(self, _):
            return jwt.PyJWK.from_json(jwt.algorithms.ECAlgorithm.to_jwk(key.public_key()), "ES256")

    monkeypatch.setattr(auth, "_keys", lambda: Keys())
    good = {"sub": "7b2f1c1e-0000-4000-8000-000000000001", "email": "a@test.dev", "aud": "authenticated",
            "iss": "https://test.supabase.co/auth/v1", "exp": time.time() + 60}

    def status(claims, signer=key):
        return TestClient(app).get("/api/me", headers={"Authorization": f"Bearer {jwt.encode(claims, signer, 'ES256')}"}).status_code

    assert status(good) == 200
    assert status(good, other) == 401
    assert status(good | {"exp": time.time() - 60}) == 401
    assert status(good | {"aud": "other"}) == 401
    assert status(good | {"iss": "https://evil.test"}) == 401
    assert TestClient(app).get("/api/me").status_code == 401


def test_failed_questions_are_shown_with_their_tokens(gemini, login):
    client, admin = login(), login("admin")
    gemini.text("Hello!")
    conversation_id = ask(client, "hi").json()["conversation_id"]
    gemini.tool("search_knowledge_base", question="Bootcamp program fees?", category="programs_and_fees")
    gemini.queue.append(RuntimeError())
    assert ask(client, "fees?", conversation_id).status_code == 503
    detail = admin.get(f"/api/analytics/conversations/{conversation_id}").json()
    failed = detail["failed"][0]
    assert failed["question"] == "fees?" and "not responding" in failed["reason"]
    replies = sum(c["input_tokens"] for c in detail["calls"] if c["query_id"] == detail["messages"][0]["query_id"])
    assert replies + failed["input_tokens"] == detail["usage"]["input_tokens"]
    overview = admin.get("/api/analytics/overview").json()
    assert overview["health"]["failed"] == 1 and overview["failed"][0]["question"] == "fees?"


def test_dashboard_can_be_limited_to_recent_days(gemini, login):
    client, admin = login(), login("admin")
    gemini.text("Hello!")
    old = ask(client, "hi").json()
    client.post("/api/feedback", json={"message_id": old["message"]["id"], "rating": "happy"})
    for table, column in (("conversations", "updated_at"), ("messages", "created_at"), ("human_feedback", "created_at"), ("call_logs", "created_at")):
        db.run(f"update {table} set {column} = {column} - interval '10 days'")
    gemini.text("Hello again!")
    new = ask(client, "hello").json()

    week, everything = (admin.get(f"/api/analytics/overview{q}").json() for q in ("?days=7", ""))
    assert (week["totals"]["conversations"], week["totals"]["questions"], week["human_feedback"]) == (1, 1, [])
    assert (everything["totals"]["conversations"], everything["totals"]["questions"]) == (2, 2)
    assert everything["totals"]["input_tokens"] == 2 * week["totals"]["input_tokens"] > 0
    assert week["sources"] == {"human": 0, "ai": 0, "none": 1} and everything["sources"] == {"human": 1, "ai": 0, "none": 1}
    # Quiet days are included as zero.
    assert len(week["daily"]) == 1 and len(everything["daily"]) == 11 and everything["daily"][5]["tokens"] == 0
    assert [c["id"] for c in admin.get("/api/analytics/conversations?days=7").json()] == [new["conversation_id"]]
    assert admin.get("/api/analytics/overview?days=0").status_code == 422


def test_empty_dashboard(login):
    data = login("admin").get("/api/analytics/overview?days=7").json()
    assert data["daily"] == [] and data["totals"]["conversations"] == 0
