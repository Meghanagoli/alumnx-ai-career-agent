"""The agent: Gemini picks a tool, the backend runs it, Gemini writes the reply."""
import json
import uuid

from google.genai import types
from pydantic import BaseModel, ValidationError

from . import db, jobs, knowledge, llm, ranking, resume
from .auth import User
from .config import get_settings
from .limits import Context, start_request
from .prompts import NOT_FOUND, REASONS_PROMPT, REFUSAL, SYSTEM_PROMPT, TOOLS

UPLOAD_FIRST = "Please upload your resume as a PDF or DOCX file, and I will find jobs that match it."
JOBS_DOWN = "I could not reach the Alumnx Jobs portal just now. Please try again in a few minutes."


class NotFound(Exception):
    pass


class Reason(BaseModel):
    job_number: int
    reason: str


class Reasons(BaseModel):
    reasons: list[Reason]


def new_context(user: User, conversation_id: str | None) -> Context:
    if conversation_id:
        found = db.row("select updated_at > now() - %s * interval '1 hour' as is_open from conversations where id = %s and user_id = %s",
                       get_settings().session_gap_hours, conversation_id, user.id)
        if not found:
            raise NotFound
        if not found["is_open"]:
            # After a long gap this is a new request, so old messages are not sent to Gemini.
            # The old chat stays in the history. The saved resume profile is still used.
            conversation_id = None
    return Context(query_id=str(uuid.uuid4()), user_id=user.id, conversation_id=conversation_id or str(uuid.uuid4()),
                   limit_factor=get_settings().limit_factor(user.email))


def _history(conversation_id: str) -> list[types.Content]:
    recent = db.rows("select role, content from messages where conversation_id = %s order by id desc limit %s",
                     conversation_id, get_settings().history_messages)[::-1]
    while recent and recent[0]["role"] == "assistant":
        recent.pop(0)
    return [types.Content(role="user" if m["role"] == "user" else "model", parts=[types.Part(text=m["content"])]) for m in recent]


def usage(where: str, value: str) -> dict:
    assert where in ("query_id", "conversation_id")
    total = db.row(f"""select coalesce(sum(input_tokens), 0)::int as input_tokens, coalesce(sum(output_tokens), 0)::int as output_tokens,
                       coalesce(sum(cost_usd), 0)::float as cost_usd from call_logs where {where} = %s and kind = 'gemini'""", value)
    return total | {"cost_inr": total["cost_usd"] * get_settings().inr_per_usd}


def _save(ctx: Context, user_text: str, reply: str, category: str, payload: dict) -> dict:
    """Saves both messages together, so a failed request leaves no half conversation."""
    with db.pool().connection() as conn:
        conn.execute("""insert into conversations (id, user_id, title) values (%s, %s, %s)
                        on conflict (id) do update set updated_at = now()""",
                     (ctx.conversation_id, ctx.user_id, user_text[:60]))
        conn.execute("insert into messages (conversation_id, query_id, role, content, category) values (%s, %s, 'user', %s, %s)",
                     (ctx.conversation_id, ctx.query_id, user_text, category))
        saved = conn.execute("""insert into messages (conversation_id, query_id, role, content, category, payload)
                                values (%s, %s, 'assistant', %s, %s, %s) returning id, role, content, category, payload, created_at""",
                             (ctx.conversation_id, ctx.query_id, reply, category, db.Jsonb(payload))).fetchone()
    return {"conversation_id": ctx.conversation_id, "message": saved | {"rating": None, "usage": usage("query_id", ctx.query_id)},
            "conversation_usage": usage("conversation_id", ctx.conversation_id)}


def _answer(ctx: Context, contents: list, call_content: types.Content, call: types.FunctionCall, args: dict) -> tuple[str, str, dict]:
    question, category = args.get("question") or "", args.get("category") or "other"
    if cached := knowledge.cached_answer(ctx, question):
        return cached["answer"], category, {"answered": True, "cached": True, "sources": cached["sources"]}
    chunks = knowledge.search(ctx, question)
    if not chunks:
        return REFUSAL, category, {"answered": False}
    result = types.Part(function_response=types.FunctionResponse(
        id=call.id, name=call.name, response={"results": [{"section": c["section"], "content": c["content"]} for c in chunks]}))
    response = llm.generate(
        ctx, "kb_answer", contents + [call_content, types.Content(role="user", parts=[result])], 700,
        system_instruction=SYSTEM_PROMPT, tools=TOOLS,
        tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode="NONE")))
    reply = (response.text or "").strip()
    if not reply:
        raise llm.AIUnavailable
    answered = NOT_FOUND not in reply
    sources = list(dict.fromkeys(c["section"].split(" > ")[-1] for c in chunks)) if answered else []
    # Later answers may depend on the chat, so only a first question is safe to reuse for other users.
    if answered and len(contents) == 1:
        knowledge.save_answer(question, reply, sources)
    return reply, category, {"answered": answered, "sources": sources}


def _add_reasons(ctx: Context, profile: resume.ResumeProfile, cards: list[dict], found: list[jobs.Job]) -> None:
    """If this fails, the ranked jobs are still shown without reasons."""
    details = {(j.link, j.title): j.description[:600] for j in found}
    data = {
        "candidate": profile.model_dump(include={"headline", "total_years", "skills"}),
        "jobs": [{"job_number": i, "title": c["title"], "company": c["company"], "matched": c["matched"], "missing": c["missing"][:8],
                  "description": details.get((c["link"], c["title"]), "")} for i, c in enumerate(cards, start=1)],
    }
    try:
        response = llm.generate(ctx, "job_reasons", [types.UserContent(json.dumps(data, ensure_ascii=False))], 800,
                                system_instruction=REASONS_PROMPT, response_mime_type="application/json", response_schema=Reasons)
        for item in Reasons.model_validate_json(response.text or "").reasons:
            if 1 <= item.job_number <= len(cards):
                cards[item.job_number - 1]["reason"] = item.reason
    except (llm.AIUnavailable, ValidationError):
        pass


def _job_reply(ctx: Context, found: list[jobs.Job], profile: resume.ResumeProfile | None, label: str) -> tuple[str, dict]:
    if not found:
        return f"I found no jobs for {label} right now. Try another role or skill, such as \"Python developer\".", {"jobs": []}
    if profile:
        cards = ranking.rank(profile, found)
        scored = [c for c in cards if c["score"] is not None]
        if scored:
            _add_reasons(ctx, profile, scored, found)
            intro = f"I found {len(found)} jobs for {label}. These match your resume best:"
        else:
            intro = f"I found {len(found)} jobs for {label}. The portal does not list their skills, so I cannot score them:"
    else:
        cards = [ranking.card(j) for j in found[:5]]
        intro = f"Here are jobs for {label}. Upload your resume to see how well you match:"
    listing = "\n".join(f"{i}. {c['title']}" + (f" at {c['company']}" if c["company"] else "") for i, c in enumerate(cards, start=1))
    return f"{intro}\n{listing}", {"jobs": cards}


def chat(user: User, text: str, conversation_id: str | None) -> dict:
    ctx = new_context(user, conversation_id)
    start_request(ctx, user)
    profile = resume.load_profile(user.id)
    note = "available" if profile else "not available"
    contents = _history(ctx.conversation_id) + [types.UserContent(f"{text}\n\n[Resume profile: {note}]")]
    response = llm.generate(ctx, "tool_selection", contents, 400, system_instruction=SYSTEM_PROMPT, tools=TOOLS,
                            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
    call = (response.function_calls or [None])[0]
    if call is None:
        reply, category, payload = (response.text or "").strip(), "general", {}
        if not reply:
            raise llm.AIUnavailable
    elif call.name == "search_knowledge_base":
        # Keep only this call, because each call in the history needs a matching result.
        parts = [p for p in response.candidates[0].content.parts if p.function_call is None or p.function_call is call]
        args = dict(call.args or {})
        args["question"] = args.get("question") or text
        reply, category, payload = _answer(ctx, contents, types.Content(role="model", parts=parts), call, args)
    elif call.name in jobs.ALLOWED_TOOLS:
        reply, category, payload = _find_jobs(ctx, call, profile, text)
    else:
        raise llm.AIUnavailable
    return _save(ctx, text, reply, category, payload)


def _find_jobs(ctx: Context, call: types.FunctionCall, profile, text: str) -> tuple[str, str, dict]:
    by_resume = call.name == "search_jobs_by_resume"
    category = "resume_jobs" if by_resume else "job_search"
    if by_resume and not profile:
        return UPLOAD_FIRST, category, {}
    try:
        if by_resume:
            found, label = jobs.by_resume(ctx, profile), "your resume"
        else:
            keyword = str((call.args or {}).get("keyword") or text)[:60]
            found, used = jobs.by_keyword(ctx, keyword)
            label = f'"{used}"'
            if profile and found:
                found = jobs.add_skills(ctx, found, profile)
    except jobs.JobsUnavailable:
        return JOBS_DOWN, category, {}
    reply, payload = _job_reply(ctx, found, profile, label)
    return reply, category, payload


def upload_resume(user: User, filename: str, data: bytes, conversation_id: str | None) -> dict:
    ctx = new_context(user, conversation_id)
    start_request(ctx, user, "resume")
    profile = resume.extract_profile(ctx, resume.read_text(data))
    resume.save_profile(user.id, profile)
    summary = f"I read your resume. Main skills: {', '.join(profile.skills[:8]) or 'not listed'}."
    try:
        reply, payload = _job_reply(ctx, jobs.by_resume(ctx, profile), profile, "your resume")
    except jobs.JobsUnavailable:
        reply, payload = JOBS_DOWN, {}
    return _save(ctx, f"Uploaded resume: {filename[:80]}", f"{summary}\n\n{reply}", "resume_jobs", payload)
