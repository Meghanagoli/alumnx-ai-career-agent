from google.genai import types

from app import db, knowledge
from app.config import create_once, get_settings
from app.prompts import REFUSAL, SYSTEM_PROMPT


def ask(client, text, conversation_id=None):
    return client.post("/api/chat", json={"message": text, "conversation_id": conversation_id})


def test_kb_answer_uses_two_calls_and_top_chunk(gemini, login):
    gemini.tool("search_knowledge_base", question="What are the bootcamp program fees?", category="programs_and_fees")
    gemini.text("The bootcamp costs Rs 5000.")
    body = ask(login(), "fees?").json()
    assert body["message"]["content"] == "The bootcamp costs Rs 5000."
    assert body["message"]["payload"]["sources"][0] == "Fees"
    first, second = gemini.calls
    assert first.config.system_instruction == SYSTEM_PROMPT
    assert [f.name for f in first.config.tools[0].function_declarations] == [
        "search_knowledge_base", "search_jobs_by_resume", "search_jobs_by_keyword"]
    call, result = second.contents[-2:]
    assert call.parts[0].thought_signature == b"sig"
    assert "Rs 5000" in str(result.parts[0].function_response.response)
    assert second.config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.NONE


def test_unrelated_question_is_refused_without_a_second_call(gemini, login):
    gemini.tool("search_knowledge_base", question="Who won yesterday's cricket match?", category="other")
    body = ask(login(), "who won?").json()
    assert body["message"]["content"] == REFUSAL
    assert body["message"]["payload"] == {"answered": False}
    assert len(gemini.calls) == 1


def test_greeting_needs_no_tool(gemini, login):
    gemini.text("Hello!")
    body = ask(login(), "hi").json()
    assert (body["message"]["content"], body["message"]["category"]) == ("Hello!", "general")
    assert not gemini.embeds


def test_history_is_sent_saved_and_limited_to_ten_messages(gemini, login):
    client, conversation_id = login(), None
    for i in range(7):
        gemini.text(f"reply {i}")
        conversation_id = ask(client, f"message {i}", conversation_id).json()["conversation_id"]
    sent = gemini.calls[-1].contents
    assert len(sent) == 11 and sent[0].parts[0].text == "message 1" and sent[-2].parts[0].text == "reply 5"
    messages = client.get(f"/api/conversations/{conversation_id}").json()["messages"]
    assert len(messages) == 14 and messages[0]["content"] == "message 0"
    assert [c["id"] for c in client.get("/api/conversations").json()] == [conversation_id]


def test_cache_serves_other_users_and_skips_the_answer_call(gemini, login):
    gemini.tool("search_knowledge_base", question="Bootcamp program fees?", category="programs_and_fees")
    gemini.text("Rs 5000.")
    ask(login("one"), "fees")
    gemini.tool("search_knowledge_base", question="bootcamp program FEES", category="programs_and_fees")
    body = ask(login("two"), "tell me fees").json()
    assert body["message"]["content"] == "Rs 5000." and body["message"]["payload"]["cached"]
    assert body["message"]["payload"]["sources"][0] == "Fees"
    assert len(gemini.calls) == 3 and len(gemini.embeds) == 1


def test_answers_given_mid_conversation_and_refusals_are_not_cached(gemini, login):
    client = login()
    gemini.text("Hello!")
    conversation_id = ask(client, "hi").json()["conversation_id"]
    gemini.tool("search_knowledge_base", question="Bootcamp program fees?", category="programs_and_fees")
    gemini.text("As I said, Priya, Rs 5000.")
    ask(client, "fees", conversation_id)
    gemini.tool("search_knowledge_base", question="Bootcamp program refund rules?", category="programs_and_fees")
    gemini.text(REFUSAL)
    assert ask(client, "refund").json()["message"]["payload"]["answered"] is False
    assert db.rows("select * from answer_cache") == []


def test_usage_per_stage_query_and_conversation(gemini, login):
    client = login()
    gemini.text("Hello!")
    first = ask(client, "hi").json()
    gemini.text("Welcome!")
    second = ask(client, "thanks", first["conversation_id"]).json()
    assert first["message"]["usage"]["input_tokens"] == 1000 and first["message"]["usage"]["output_tokens"] == 100
    assert abs(first["message"]["usage"]["cost_usd"] - 0.0004) < 1e-9
    assert abs(first["message"]["usage"]["cost_inr"] - 0.0372) < 1e-9
    assert second["conversation_usage"]["input_tokens"] == 2000


def test_users_cannot_open_or_continue_each_others_chats(gemini, login):
    gemini.text("Hello!")
    conversation_id = ask(login("one"), "hi").json()["conversation_id"]
    message_id = db.row("select max(id) as id from messages")["id"]
    other = login("two")
    assert other.get(f"/api/conversations/{conversation_id}").status_code == 404
    assert ask(other, "hi", conversation_id).status_code == 404
    assert other.post("/api/feedback", json={"message_id": message_id, "rating": "happy"}).status_code == 404
    assert other.get("/api/conversations").json() == []
    assert len(gemini.calls) == 1


def test_gemini_failure_is_reported_and_saves_nothing(gemini, login):
    gemini.queue.append(RuntimeError("secret detail"))
    response = ask(login(), "hi")
    assert response.status_code == 503 and "secret" not in response.text
    assert db.rows("select * from messages") == []
    log = db.row("select ok, detail from call_logs where kind = 'gemini'")
    assert log == {"ok": False, "detail": {"error": "RuntimeError", "code": None}}


def test_message_length_is_limited(gemini, login):
    assert ask(login(), "x" * 1001).status_code == 422
    assert ask(login(), "   ").status_code == 422
    assert not gemini.calls


def test_minute_limit_blocks_before_gemini_and_reviewer_has_more(gemini, login):
    client, reviewer = login(), login("reviewer")
    for _ in range(22):
        gemini.text("Hello!")
    codes = [ask(client, "hi").status_code for _ in range(11)]
    assert codes == [200] * 10 + [429] and len(gemini.calls) == 10
    assert [ask(reviewer, "hi").status_code for _ in range(12)] == [200] * 12


def test_daily_message_token_and_cost_limits(gemini, login, monkeypatch):
    client, settings = login(), get_settings()
    monkeypatch.setattr(settings, "user_tokens_per_day", 500)
    assert "usage limit" in ask(client, "hi").json()["detail"]
    monkeypatch.undo()
    monkeypatch.setattr("app.llm.client", lambda: gemini)
    monkeypatch.setattr(settings, "app_cost_per_day_inr", 0.001)
    assert ask(client, "hi").status_code == 429
    monkeypatch.setattr(settings, "app_cost_per_day_inr", 10)
    monkeypatch.setattr(settings, "user_messages_per_day", 2)
    assert "message limit" in ask(client, "hi").json()["detail"]
    assert not gemini.calls


def test_ip_limit(gemini, login, monkeypatch):
    monkeypatch.setattr(get_settings(), "ip_requests_per_minute", 2)
    for _ in range(3):
        gemini.text("Hello!")
    assert [ask(login(n), "hi").status_code for n in "abc"] == [200, 200, 429]


def test_combining_rewards_chunks_found_by_both_searches():
    assert knowledge.combine([1, 2, 3], [3, 9]) == [3, 1, 2, 9]


def test_partial_answer_is_not_counted_or_cached_as_answered(gemini, login):
    gemini.tool("search_knowledge_base", question="Bootcamp program fees in Dubai?", category="programs_and_fees")
    gemini.text("It costs Rs 5000. I don't have information about Dubai in the Alumnx Knowledge Base.")
    assert ask(login(), "fees in Dubai?").json()["message"]["payload"]["answered"] is False
    assert db.rows("select * from answer_cache") == []


def test_parallel_first_requests_share_one_client():
    import time
    from concurrent.futures import ThreadPoolExecutor

    @create_once
    def make():
        time.sleep(0.05)
        return object()

    with ThreadPoolExecutor(5) as workers:
        assert len({id(o) for o in workers.map(lambda _: make(), range(5))}) == 1


def test_long_gap_starts_a_new_conversation(gemini, login):
    client = login()
    for reply in ("one", "two", "three"):
        gemini.text(reply)
    old = ask(client, "first").json()["conversation_id"]
    db.run("update conversations set updated_at = now() - interval '5 hours'")
    assert ask(client, "soon after", old).json()["conversation_id"] == old
    db.run("update conversations set updated_at = now() - interval '7 hours'")
    new = ask(client, "next day", old).json()["conversation_id"]
    assert new != old
    assert len(gemini.calls[-1].contents) == 1  # No old messages were sent
    assert len(client.get(f"/api/conversations/{old}").json()["messages"]) == 4
    assert [(c["id"], c["is_open"]) for c in client.get("/api/conversations").json()] == [(new, True), (old, False)]
