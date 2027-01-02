from fastapi.testclient import TestClient

from app import db
from app.main import app
from tests.test_chat import ask


def test_anyone_can_read_all_chats_in_the_dashboard_only(gemini, login):
    gemini.text("Hello!")
    conversation_id = ask(login("one"), "My question").json()["conversation_id"]
    visitor = TestClient(app)
    assert visitor.get("/api/analytics/overview").json()["totals"]["questions"] == 1
    assert visitor.get("/api/analytics/conversations").json()[0]["title"] == "My question"
    chat = visitor.get(f"/api/analytics/conversations/{conversation_id}")
    assert [m["content"] for m in chat.json()["messages"]] == ["My question", "Hello!"]
    # A visitor's ID works like a key to their chats, so the dashboard must never show it.
    assert str(db.row("select user_id from conversations")["user_id"]) not in chat.text + visitor.get("/api/analytics/conversations").text
    assert login("two").get("/api/conversations").json() == []
    assert login("two").get(f"/api/conversations/{conversation_id}").status_code == 404
    assert visitor.get("/api/analytics/conversations/00000000-0000-0000-0000-000000000000").status_code == 404


def test_requests_without_a_valid_visitor_id_are_refused(gemini):
    for headers in ({}, {"X-Visitor-Id": "abc"}):
        client = TestClient(app, headers=headers)
        assert client.get("/api/conversations").status_code == ask(client, "hi").status_code == 400
    assert not gemini.calls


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
