"""The agent: Gemini picks the tools, the backend runs them, Gemini writes the reply."""
import json
import re
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Literal

from google.genai import types
from pydantic import BaseModel, ValidationError

from . import db, jobs, knowledge, llm, ranking, resume
from .auth import User
from .config import get_settings
from .limits import Context, LimitReached, start_request
from .prompts import ANSWER_REQUEST, NOT_FOUND, PROFILE_NOTE, REASONS_PROMPT, REFUSAL, SHORTER, SHOWN_JOBS_NOTE, SYSTEM_PROMPT, TOOLS, USER_TEXT_NOTE
from .resume import ResumeProfile

UPLOAD_FIRST = "Please upload your resume as a PDF or DOCX file, and I will find jobs that match it."
JOBS_DOWN = "I could not reach the Alumnx Jobs portal just now. Please try again in a few minutes."
# A message can ask for several things. Tokens are the real limit (tokens_per_message), but a job search without
# a resume uses none, so the number of tool calls has an upper limit too.
MAX_TOOLS = 10
MAX_ANSWER_TOKENS = 2000
TOO_MANY = "That was a lot for one message, so I have not answered these yet: {}. Please send them again."
# A reply about money or guarantees must come from the Knowledge Base, never straight from Gemini.
NEEDS_KB = re.compile(r"₹|\brs\.?\s*\d|\binr\b|rupee|\blpa\b|\blakh|guarantee|\bdiscount", re.IGNORECASE)

# Each step yields a short progress text, and the last item is the finished reply.
Steps = Iterator[str | dict]


class NotFound(Exception):
    pass


class KbAnswer(BaseModel):
    answer: str
    found: Literal["full", "partial", "none"]
    used_results: list[int]


class Reason(BaseModel):
    job_number: int
    reason: str


class Reasons(BaseModel):
    reasons: list[Reason]


@dataclass
class Reply:
    """What one tool adds to the answer."""
    text: str
    category: str
    payload: dict = field(default_factory=dict)


@dataclass
class Request:
    ctx: Context
    profile: ResumeProfile | None
    history: list[dict]


def open_request(user: User, conversation_id: str | None, continue_old: bool = False) -> Request:
    """Loads everything the request needs in one query."""
    s = get_settings()
    saved = db.row(
        """select (select updated_at > now() - %s * interval '1 hour' from conversations where id = %s::uuid and user_id = %s) as is_open,
                  (select profile from resume_profiles where user_id = %s) as profile,
                  (select coalesce(json_agg(m order by m.id), '[]') from (select id, role, content, payload from messages
                    where conversation_id = %s::uuid order by id desc limit %s) m) as history""",
        s.session_gap_hours, conversation_id, user.id, user.id, conversation_id, s.history_messages)
    if conversation_id and saved["is_open"] is None:
        raise NotFound
    if conversation_id and not saved["is_open"] and not continue_old:
        # After a long gap this is a new request, so old messages are not sent to Gemini. The old chat stays in
        # the history. If the user opens that chat from the list and replies, it continues with its context.
        conversation_id, saved["history"] = None, []
    ctx = Context(query_id=str(uuid.uuid4()), user_id=user.id, conversation_id=conversation_id or str(uuid.uuid4()),
                  limit_factor=s.limit_factor(user.email))
    profile = ResumeProfile.model_validate(saved["profile"]) if saved["profile"] else None
    return Request(ctx, profile, saved["history"])


def _job_details(cards: list[dict]) -> str:
    """Lets Gemini answer questions about the jobs already shown."""
    lines = []
    for i, c in enumerate(cards, start=1):
        facts = [c["title"], c.get("company"), c.get("location"), c.get("mode"), c.get("experience") and f"experience {c['experience']}",
                 f"match {c['score']}%" if c.get("score") is not None else "", f"has {', '.join(c['matched'])}" if c.get("matched") else "",
                 f"missing {', '.join(c['missing'])}" if c.get("missing") else ""]
        lines.append(f"{i}. " + " | ".join(filter(None, facts)))
    return "\n\n[Job details: this is all the portal gave. The apply link is on the job card above.]\n" + "\n".join(lines)


def _plain(text: str) -> str:
    """Only the backend may write [notes] and <results>, so a user cannot fake them."""
    return text.translate(str.maketrans("[]<>", "()()"))


def _contents(history: list[dict], text: str) -> list[types.Content]:
    while history and history[0]["role"] == "assistant":
        history = history[1:]
    contents = []
    for m in history:
        cards = m["payload"].get("jobs")
        content = m["payload"].get("text", m["content"]) + _job_details(cards) if cards else m["content"]
        mine = m["role"] == "user"
        contents.append(types.Content(role="user" if mine else "model", parts=[types.Part(text=_plain(content) if mine else content)]))
    return contents + [types.UserContent(text)]


def _message(history: list[dict], text: str, profile: ResumeProfile | None) -> str:
    """The user's message, with the facts Gemini needs to pick a tool or to answer a question about the resume."""
    notes = "[Resume profile: not available]"
    if profile:
        facts = f"{profile.headline or 'no headline'}, {profile.total_years:g} years of experience, skills: {', '.join(profile.skills[:25])}"
        notes = f"[Resume profile: available. {_plain(facts)}]{PROFILE_NOTE}"
    notes += SHOWN_JOBS_NOTE if any(m["payload"].get("jobs") for m in history) else "\n[No jobs have been shown in this chat yet.]"
    return f"{_plain(text)}\n\n{notes}\n{USER_TEXT_NOTE}"


def usage(where: str, value: str) -> dict:
    assert where in ("query_id", "conversation_id")
    total = db.row(f"""select coalesce(sum(input_tokens), 0)::int as input_tokens, coalesce(sum(output_tokens), 0)::int as output_tokens,
                       coalesce(sum(cost_usd), 0)::float as cost_usd from call_logs where {where} = %s and kind = 'gemini'""", value)
    return total | {"cost_inr": total["cost_usd"] * get_settings().inr_per_usd}


def _save(ctx: Context, user_text: str, reply: Reply) -> dict:
    """One statement saves the chat and both messages, so a failed request leaves no half conversation."""
    saved = db.rows(
        """with chat as (insert into conversations (id, user_id, title) values (%s, %s, %s)
                         on conflict (id) do update set updated_at = now() returning id)
           insert into messages (conversation_id, query_id, role, content, category, payload)
           select chat.id, %s, m.role, m.content, %s, m.payload
           from chat, (values (1, 'user', %s, '{}'::jsonb), (2, 'assistant', %s, %s)) as m (position, role, content, payload)
           order by m.position returning id, role, content, category, payload, created_at""",
        ctx.conversation_id, ctx.user_id, user_text[:60], ctx.query_id, reply.category, user_text, reply.text, db.Jsonb(reply.payload))
    message = next(m for m in saved if m["role"] == "assistant")
    spent = {"input_tokens": ctx.input_tokens, "output_tokens": ctx.output_tokens, "cost_usd": ctx.cost_usd,
             "cost_inr": ctx.cost_usd * get_settings().inr_per_usd}
    db.flush(ctx)
    return {"conversation_id": ctx.conversation_id, "message": message | {"rating": None, "usage": spent},
            "conversation_usage": usage("conversation_id", ctx.conversation_id)}


def _write_answer(ctx: Context, request: str) -> KbAnswer:
    """An answer that is too long is cut off and is no longer valid JSON, so it is asked for once more, but shorter."""
    for prompt in (request, request + SHORTER):
        response = llm.generate(ctx, "kb_answer", [types.UserContent(prompt)], MAX_ANSWER_TOKENS,
                                system_instruction=SYSTEM_PROMPT, response_mime_type="application/json", response_schema=KbAnswer)
        try:
            return KbAnswer.model_validate_json(response.text or "")
        except ValidationError as error:
            failure = error
    raise llm.AIUnavailable from failure


def _knowledge(ctx: Context, args: dict, text: str) -> Iterator[str | Reply]:
    question, category = args.get("question") or text, args.get("category") or "other"
    yield "Searching the Knowledge Base…"
    if cached := knowledge.cached_answer(ctx, question):
        yield Reply(cached["answer"], category, {"answered": True, "cached": True, "sources": cached["sources"]})
        return
    chunks = knowledge.search(ctx, question)
    if not chunks:
        yield Reply(REFUSAL, category, {"answered": False})
        return
    yield "Writing the answer…"
    results = "\n\n".join(f"[{i}] {c['section']}\n{c['content']}" for i, c in enumerate(chunks, start=1))
    # The question already stands on its own, so the chat history is not sent again.
    result = _write_answer(ctx, ANSWER_REQUEST.format(question=_plain(question), results=results))
    if result.found == "none" or not result.answer.strip():
        yield Reply(REFUSAL, category, {"answered": False})
        return
    answer = result.answer.strip()
    used = [chunks[n - 1]["section"] for n in result.used_results if 1 <= n <= len(chunks)]
    sources = list(dict.fromkeys(map(knowledge.source_name, used)))
    answered = result.found == "full" and NOT_FOUND not in answer
    if answered:
        knowledge.save_answer(question, answer, sources)
    yield Reply(answer, category, {"answered": answered, "sources": sources})


def _add_reasons(ctx: Context, profile: ResumeProfile, cards: list[dict], found: list[jobs.Job]) -> None:
    """If this fails, the ranked jobs are still shown without reasons."""
    details = {(j.link, j.title): j.description[:600] for j in found}
    data = {
        "candidate": profile.model_dump(include={"headline", "total_years", "skills"}),
        "jobs": [{"job_number": i, "title": c["title"], "company": c["company"], "experience": c["experience"], "matched": c["matched"],
                  "missing": c["missing"][:8], "description": details.get((c["link"], c["title"]), "")} for i, c in enumerate(cards, start=1)],
    }
    try:
        response = llm.generate(ctx, "job_reasons", [types.UserContent(json.dumps(data, ensure_ascii=False))], 800,
                                system_instruction=REASONS_PROMPT, response_mime_type="application/json", response_schema=Reasons)
        for item in Reasons.model_validate_json(response.text or "").reasons:
            if 1 <= item.job_number <= len(cards):
                cards[item.job_number - 1]["reason"] = item.reason
    except (llm.AIUnavailable, LimitReached, ValidationError):
        pass


def _job_intro(count: int, label: str, elsewhere: str, scored: list[dict], has_profile: bool) -> str:
    jobs_found = f"{count} job{'' if count == 1 else 's'}"
    start = f"{elsewhere} I found {jobs_found} in other places." if elsewhere else f"I found {jobs_found} for {label}."
    if not has_profile:
        return f"{start} Upload your resume to see how well you match:"
    if not scored:
        return f"{start} The portal does not list their skills, so I cannot score them:"
    if scored[0]["score"] >= ranking.STRONG:
        return f"{start} These match your resume best:"
    return f"{start} None is a strong match for your resume, but these are the closest:"


def _find_jobs(ctx: Context, name: str, args: dict, profile: ResumeProfile | None, text: str) -> Iterator[str | Reply]:
    by_resume = name == "search_jobs_by_resume"
    category = "resume_jobs" if by_resume else "job_search"
    place = str(args.get("location") or "").strip()[:40]
    if by_resume and not profile:
        yield Reply(UPLOAD_FIRST, category)
        return
    yield "Searching Alumnx Jobs…"
    try:
        if by_resume:
            result = jobs.by_resume(ctx, profile, place)
        else:
            result = jobs.by_keyword(ctx, str(args.get("keyword") or text)[:60], place)
            if profile and result.jobs:
                result.jobs = jobs.add_skills(ctx, result.jobs, profile)
    except jobs.JobsUnavailable:
        yield Reply(JOBS_DOWN, category)
        return
    label = "your resume" if by_resume else f'"{result.keyword}"'
    if not result.jobs:
        yield Reply(f"I found no jobs for {label} right now. Try another role or skill, such as \"Python developer\".", category, {"jobs": []})
        return
    elsewhere = "" if result.in_location else f"I found no jobs for {label} in {place}."
    if place and result.in_location:
        label += f" in {place}"
    scored = []
    if profile:
        cards = ranking.rank(profile, result.jobs)
        scored = [c for c in cards if c["score"] is not None]
        if scored:
            yield "Comparing the jobs with your resume…"
            _add_reasons(ctx, profile, scored, result.jobs)
    else:
        cards = [ranking.card(j) for j in result.jobs[:5]]
    intro = _job_intro(len(result.jobs), label, elsewhere, scored, bool(profile))
    listing = "\n".join(f"{i}. {c['title']}" + (f" at {c['company']}" if c["company"] else "") for i, c in enumerate(cards, start=1))
    # "text" is shown above the job cards. The full content is used where there are no cards.
    yield Reply(f"{intro}\n{listing}", category, {"jobs": cards, "text": intro})


def _run(steps: Iterator[str | Reply], replies: list[Reply]) -> Iterator[str]:
    for step in steps:
        if isinstance(step, Reply):
            replies.append(step)
        else:
            yield step


def _join(replies: list[Reply]) -> Reply:
    payload: dict = {}
    for reply in replies:
        payload |= reply.payload
    if len(answers := [r.payload for r in replies if "answered" in r.payload]) > 1:
        payload["answered"] = all(a["answered"] for a in answers)
        payload["sources"] = list(dict.fromkeys(source for a in answers for source in a.get("sources", [])))
    searches = [r for r in replies if r.payload.get("jobs")]
    if len(searches) > 1:
        # The first card of each search carries its heading, and the text above holds everything else.
        payload["jobs"] = [card | {"heading": r.payload["text"]} if i == 0 else card
                           for r in searches for i, card in enumerate(r.payload["jobs"])]
        payload["text"] = "\n\n".join(r.text for r in replies if r not in searches)
    elif "text" in payload:
        payload["text"] = "\n\n".join(r.payload.get("text", r.text) for r in replies)
    return Reply("\n\n".join(r.text for r in replies), replies[0].category, payload)


def _finish(ctx: Context, user_text: str, steps: Steps) -> Steps:
    """Records why a request failed, and always writes the logs."""
    try:
        yield from steps
    except LimitReached:
        raise
    except Exception as error:
        reason = str(error) if isinstance(error, (llm.AIUnavailable, resume.ResumeError)) else type(error).__name__
        db.log(ctx, "request", "failed", ok=False, question=user_text[:300], reason=reason)
        raise
    finally:
        db.flush(ctx)


def chat_steps(user: User, text: str, conversation_id: str | None, continue_old: bool = False) -> Steps:
    request = open_request(user, conversation_id, continue_old)
    return _finish(request.ctx, text, _chat(request, text))


def _chat(request: Request, text: str) -> Steps:
    start_request(request.ctx)
    replies: list[Reply] = []
    yield from _run(_answer(request, text), replies)
    yield _save(request.ctx, text, _join(replies))


def _answer(request: Request, text: str) -> Iterator[str | Reply]:
    """Gemini picks the tools for the message, and each tool adds its reply."""
    ctx, profile = request.ctx, request.profile
    yield "Understanding your question…"
    contents = _contents(request.history, _message(request.history, text, profile))
    response = llm.generate(ctx, "tool_selection", contents, 600, system_instruction=SYSTEM_PROMPT, tools=TOOLS,
                            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
    # The same tool can be called more than once, such as for two job searches. Only exact repeats are dropped.
    calls = []
    for call in response.function_calls or []:
        if (call.name, dict(call.args or {})) not in calls:
            calls.append((call.name, dict(call.args or {})))
    if not calls:
        reply = (response.text or "").strip()
        if not reply:
            raise llm.AIUnavailable
        if NEEDS_KB.search(reply):
            yield from _knowledge(ctx, {}, text)
        else:
            yield Reply(reply, "general")
    # Knowledge Base answers come first, because job cards are shown below the text.
    left_out = []
    for i, (name, args) in enumerate(sorted(calls, key=lambda call: call[0] != "search_knowledge_base")):
        if i >= MAX_TOOLS or ctx.input_tokens + ctx.output_tokens > get_settings().tokens_per_message:
            left_out.append(args.get("question") or f"{args.get('keyword') or 'resume'} jobs")
            continue
        if name == "search_knowledge_base":
            for step in _knowledge(ctx, args, text):
                if len(calls) > 1 and isinstance(step, Reply) and step.text == REFUSAL:
                    # Says which of the questions has no answer.
                    step.text = f"**{args.get('question') or text}** {REFUSAL}"
                yield step
        elif name in jobs.ALLOWED_TOOLS:
            yield from _find_jobs(ctx, name, args, profile, text)
        else:
            raise llm.AIUnavailable
    if left_out:
        yield Reply(TOO_MANY.format(", ".join(left_out)), "general")


def resume_steps(user: User, filename: str, data: bytes, conversation_id: str | None, continue_old: bool = False, text: str = "") -> Steps:
    """The user can send a question together with the resume. Without one, the resume is matched with jobs."""
    request = open_request(user, conversation_id, continue_old)
    user_text = f"Uploaded resume: {' '.join(filename.split())[:80]}" + (f"\n{text}" if text else "")
    return _finish(request.ctx, user_text, _resume(request, user_text, data, text))


def _resume(request: Request, user_text: str, data: bytes, text: str) -> Steps:
    ctx = request.ctx
    start_request(ctx, "resume")
    yield "Reading your resume…"
    profile = resume.extract_profile(ctx, resume.read_text(data))
    resume.save_profile(ctx.user_id, profile)
    summary = f"I read your resume. Main skills: {', '.join(profile.skills[:8]) or 'not listed'}."
    replies = [Reply(summary, "resume_jobs")]
    if text:
        request.profile = profile
        yield from _run(_answer(request, text), replies)
        replies[0].category = replies[1].category
    else:
        yield from _run(_find_jobs(ctx, "search_jobs_by_resume", {}, profile, ""), replies)
    yield _save(ctx, user_text, _join(replies))


def last(steps: Steps) -> dict:
    """Runs all steps and returns the finished reply."""
    result = None
    for result in steps:
        pass
    return result


def chat(user: User, text: str, conversation_id: str | None, continue_old: bool = False) -> dict:
    return last(chat_steps(user, text, conversation_id, continue_old))
