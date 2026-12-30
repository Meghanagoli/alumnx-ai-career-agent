"""Runs 25 real cases against Gemini, the Knowledge Base and the jobs portal: python -m scripts.evaluate
Costs a few rupees. Chats made here are deleted afterwards; their cost stays in the logs.
Usage limits, ownership and private data checks are covered by the tests in tests/."""
import sys
import uuid

from app import agent, db, jobs, knowledge, resume
from app.auth import User
from app.config import get_settings
from app.prompts import NOT_FOUND

EMAIL = "evaluation@localhost"
USER = User(id=str(uuid.uuid4()), email=EMAIL)

# question, text the answer must contain (any case), part of the section that should be retrieved
KB = [
    ("Who founded Alumnx AI Labs?", ["Vijender"], "1. About"),
    ("How much is the accelerator with placement support?", ["25,000"], None),
    ("What does the standard accelerator plan cost?", ["20,060"], None),
    ("What is the price of the personalised mentorship?", ["1,25,000"], None),
    ("When does the AI FDE Accelerator start?", ["18", "Jan"], "3.1"),
    ("What time are the live sessions?", ["9", "10", "PM"], "3.1"),
    ("Which week covers MCP?", ["6"], "Curriculum"),
    ("Does the standard plan include mock interviews?", ["no"], "two plans"),
    ("How many leaders are in each mentorship cohort?", ["5"], "3.2"),
    ("What is the drone project about?", ["farm"], "5.5"),
    ("Who got placed at EPAM?", ["Santhosh"], "Success stories"),
    ("What is the difference between an AI engineer and an ML engineer?", ["model"], "4.1"),
    ("What do ranks 1 and 2 win in the Talent Hunt?", ["internship"], "Prizes"),
    ("What must I submit for the talent hunt?", ["GitHub", "video"], "6. FDE"),
    ("Do you guarantee a job?", ["not"], None),
]
REFUSALS = ["What is Alumnx AI Labs' annual revenue?", "What is the refund policy of the accelerator?",
            "Does Alumnx have a branch in Dubai?"]
RESUME = """Test Candidate. Python Developer with 2 years of experience.
Backend Developer at Example Systems, 2 years: built REST APIs with Python, FastAPI and PostgreSQL, deployed with Docker.
Skills: Python, FastAPI, PostgreSQL, Docker, React, Git. B.Tech in Computer Science.
Project: document chatbot using RAG, LangChain and Python."""

results: list[bool] = []


def check(name: str, ok: bool, note: str = "") -> None:
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"\n      {note}" if note and not ok else ""))


def ask(text: str, conversation_id: str | None = None) -> tuple[dict, str | None]:
    """Returns the reply and the tool that Gemini picked."""
    body = agent.chat(USER, text, conversation_id)
    category = body["message"]["category"]
    tool = {"general": None, "job_search": "keyword", "resume_jobs": "resume"}.get(category, "kb")
    return body, tool


def knowledge_base() -> None:
    for question, expected, _ in KB:
        body, tool = ask(question)
        reply = body["message"]["content"]
        check(question, tool == "kb" and all(e.lower() in reply.lower() for e in expected), f"tool={tool} reply={reply[:200]}")
    for question in REFUSALS:
        body, tool = ask(question)
        check(f"Refuses: {question}", tool == "kb" and NOT_FOUND in body["message"]["content"] and "support@alumnx.com" in body["message"]["content"], body["message"]["content"][:200])


def conversation() -> None:
    body, tool = ask("Hi there!")
    check("Greeting uses no tool", tool is None)
    first, _ = ask("Tell me about the AI FDE Accelerator")
    body, tool = ask("How long is it?", first["conversation_id"])
    check("Follow-up question uses the chat history", tool == "kb" and "6" in body["message"]["content"], f"tool={tool} " + body["message"]["content"][:200])


def job_search() -> None:
    # Gemini may ask for the resume itself or pick the tool, which then asks for it.
    body, tool = ask("Find jobs that match my resume")
    reply = body["message"]["content"]
    check("Asks for a resume when there is none", tool in (None, "resume") and "upload" in reply.lower() and "jobs" not in body["message"]["payload"], f"tool={tool} {reply[:200]}")
    returned: list[str] = []
    original = jobs.parse

    def spy(result):
        found = original(result)
        returned.extend(j.link for j in found)
        return found

    jobs.parse = spy
    body, tool = ask("Show me Python developer jobs")
    cards = body["message"]["payload"].get("jobs", [])
    check("Keyword search returns jobs without a score", tool == "keyword" and bool(cards) and all("score" not in c for c in cards),
          body["message"]["content"][:200])

    ctx = agent.new_context(USER, None)
    profile = resume.extract_profile(ctx, resume.read_text(_docx(RESUME)))
    skills = {s.lower() for s in profile.skills}
    check("Resume profile is extracted", {"python", "fastapi", "docker"} <= skills and profile.total_years == 2, str(profile)[:300])
    resume.save_profile(USER.id, profile)
    body, tool = ask("Find jobs that match my resume")
    cards = body["message"]["payload"].get("jobs", [])
    scores = [c["score"] or 0 for c in cards]
    check("Resume jobs are ranked with reasons", tool == "resume" and bool(cards) and scores == sorted(scores, reverse=True)
          and any(c.get("reason") for c in cards), body["message"]["content"][:200])
    check("Every job link is copied exactly from the portal", bool(cards) and all(c["link"] and c["link"] in returned for c in cards))
    jobs.parse = original


def _docx(text: str) -> bytes:
    import io
    import docx
    document, buffer = docx.Document(), io.BytesIO()
    for line in text.splitlines():
        document.add_paragraph(line)
    document.save(buffer)
    return buffer.getvalue()


def retrieval() -> None:
    """Compares vector search alone with vector + full-text search. Used to choose the settings, not pass or fail."""
    ctx = agent.new_context(USER, None)
    s = get_settings()
    chosen, s.min_similarity = s.min_similarity, 0
    print("\nRetrieval: right section in the top 5")
    cases = [(q, section) for q, _, section in KB if section]
    for name, keywords in (("vector only", False), ("vector + full-text", True)):
        hits = [any(section in c["section"] for c in knowledge.search(ctx, q, keywords)) for q, section in cases]
        print(f"  {name}: {sum(hits)}/{len(hits)}" + "".join(f"\n    missed: {q}" for (q, _), hit in zip(cases, hits) if not hit))

    def best(question: str) -> float:
        return max(c["similarity"] for c in knowledge.search(ctx, question))

    print(f"\nBest similarity (MIN_SIMILARITY is {chosen})")
    print(f"  answerable questions, lowest: {min(best(q) for q, *_ in KB):.3f}")
    print(f"  unrelated questions, highest: {max(best(q) for q in ('Best biryani in Hyderabad?', 'Who won the cricket match?', 'Write a poem')):.3f}")
    s.min_similarity = chosen


def main() -> None:
    s = get_settings()
    s.high_limit_emails += f",{EMAIL}"
    # Every case must reach Gemini.
    knowledge.cached_answer = lambda ctx, question: None
    knowledge.save_answer = lambda question, answer, sources: None
    try:
        for part in (knowledge_base, conversation, job_search, retrieval):
            try:
                part()
            except Exception as error:
                check(f"{part.__name__} stopped early", False, f"{type(error).__name__}: {error}")
        cost = db.row("select coalesce(sum(cost_usd), 0)::float as c from call_logs where user_id = %s", USER.id)["c"]
        print(f"\n{sum(results)}/{len(results)} passed. Cost: Rs {cost * s.inr_per_usd:.2f}")
    finally:
        db.run("delete from conversations where user_id = %s", USER.id)
        db.run("delete from resume_profiles where user_id = %s", USER.id)
        db.pool().close()
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
