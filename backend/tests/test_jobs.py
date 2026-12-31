import io

import docx
import pymupdf
import pytest

from app import db, jobs, ranking, resume
from app.prompts import SHOWN_JOBS_NOTE
from app.agent import JOBS_DOWN, UPLOAD_FIRST
from app.jobs import Job
from app.resume import ResumeProfile
from tests.conftest import PROFILE, RESUME
from tests.test_chat import ask


def pdf(text: str, **save) -> bytes:
    document = pymupdf.open()
    document.new_page().insert_textbox((50, 50, 550, 800), text)
    return document.tobytes(**save)


def upload(client, data, name="resume.pdf"):
    return client.post("/api/resume", files={"file": (name, data)})


def queue_resume(gemini):
    gemini.text(ResumeProfile(**PROFILE).model_dump_json())
    gemini.text('{"reasons": [{"job_number": 1, "reason": "You know Python."}, {"job_number": 99, "reason": "x"}]}')


def test_resume_upload_ranks_jobs_and_keeps_original_links(gemini, portal, login):
    queue_resume(gemini)
    body = upload(login(), pdf(RESUME)).json()
    cards = body["message"]["payload"]["jobs"]
    assert [c["title"] for c in cards][0] == "Python Developer"
    assert cards[0]["link"] == "https://jobs.test/2?ref=a&b=1" and cards[0]["reason"] == "You know Python."
    assert cards[0]["matched"] == ["FastAPI", "Python", "SQL"] and cards[0]["missing"] == ["Docker"]
    assert "Java Engineer" not in [c["title"] for c in cards]  # A poor match
    assert (cards[-1]["title"], cards[-1]["score"]) == ("Office Helper", None)  # No skills, so no score


def test_a_question_can_be_sent_with_the_resume(gemini, portal, login):
    client = login()
    gemini.text(ResumeProfile(**PROFILE).model_dump_json())
    gemini.text("Your strongest skill is Python.")
    data = {"message": "What is my strongest skill?"}
    message = client.post("/api/resume", files={"file": ("cv.pdf", pdf(RESUME))}, data=data).json()["message"]
    assert message["content"].endswith("Your strongest skill is Python.") and message["category"] == "general" and portal.received == []
    asked = gemini.calls[-1].contents[-1].parts[0].text
    assert asked.startswith("What is my strongest skill?") and "Resume profile: available." in asked and "FastAPI" in asked
    assert db.row("select content from messages where role = 'user'")["content"] == "Uploaded resume: cv.pdf\nWhat is my strongest skill?"
    assert client.post("/api/resume", files={"file": ("cv.pdf", pdf(RESUME))}, data={"message": "x" * 1001}).status_code == 422


def test_contact_details_never_reach_gemini_portal_logs_or_database(gemini, portal, login):
    queue_resume(gemini)
    upload(login(), pdf(RESUME))
    stored = str(db.rows("select * from call_logs")) + str(db.rows("select * from resume_profiles")) + str(db.rows("select * from messages"))
    sent = str(gemini.calls) + str(portal.received)
    for secret in ("priya@example.com", "98765"):
        assert secret not in stored + sent
    assert "secret-link" not in stored + sent
    assert "2019 - 2023" in str(gemini.calls[0].contents)


def test_saved_profile_is_used_later_and_can_be_deleted(gemini, portal, login):
    client = login()
    queue_resume(gemini)
    upload(client, pdf(RESUME))
    gemini.tool("search_jobs_by_resume")
    gemini.text('{"reasons": []}')
    assert ask(client, "jobs for me").json()["message"]["payload"]["jobs"][0]["score"]
    client.delete("/api/resume")
    gemini.tool("search_jobs_by_resume")
    assert ask(client, "jobs for me").json()["message"]["content"] == UPLOAD_FIRST


def test_keyword_search_without_resume_keeps_portal_order_and_has_no_score(gemini, portal, login):
    gemini.tool("search_jobs_by_keyword", keyword="developer")
    cards = ask(login(), "developer jobs").json()["message"]["payload"]["jobs"]
    assert [c["title"] for c in cards] == ["Java Engineer", "Python Developer", "Office Helper"]
    assert all("score" not in c for c in cards)
    assert cards[2]["link"] == ""  # A javascript: link is never passed on
    assert portal.received == [("keyword", "developer")] and len(gemini.calls) == 1


def test_no_jobs_and_portal_failure(gemini, portal, login):
    client = login()
    portal.jobs = []
    gemini.tool("search_jobs_by_keyword", keyword="pilot")
    assert "no jobs" in ask(client, "pilot").json()["message"]["content"]
    portal.fail = True
    gemini.tool("search_jobs_by_keyword", keyword="pilot")
    assert ask(client, "pilot").json()["message"]["content"] == JOBS_DOWN
    assert db.row("select ok from call_logs where kind = 'mcp' order by id desc limit 1") == {"ok": False}


def test_jobs_are_shown_even_if_reasons_fail(gemini, portal, login):
    gemini.text(ResumeProfile(**PROFILE).model_dump_json())
    gemini.queue.append(RuntimeError())
    cards = upload(login(), pdf(RESUME)).json()["message"]["payload"]["jobs"]
    assert len(cards) == 2 and "reason" not in cards[0]


def test_post_job_can_never_be_called(gemini, portal, login):
    with pytest.raises(AssertionError):
        jobs._search(None, "post_job", (), "x", [])
    gemini.tool("post_job", title="x")
    assert ask(login(), "post a job").status_code == 503
    assert portal.received == []


def test_docx_with_tables_is_read():
    document, buffer = docx.Document(), io.BytesIO()
    document.add_paragraph("Python Developer with two years of experience " * 3)
    document.add_table(1, 1).cell(0, 0).text = "FastAPI"
    document.save(buffer)
    assert "FastAPI" in resume.read_text(buffer.getvalue())


@pytest.mark.parametrize("data, message", [
    (b"MZ program", "PDF or DOCX"), (b"%PDF-broken", "could not open"), (b"PKbroken", "could not open"),
    (pdf("short"), "enough text"),
    (pdf(RESUME, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="a", owner_pw="b"), "password"),
    (b"\xd0\xcf\x11\xe0 old word file", "save it as .docx or PDF"),
    (b"%PDF" + b"0" * (5 * 1024 * 1024), "smaller than 5 MB")])
def test_bad_files_are_rejected_before_gemini(gemini, login, data, message):
    response = upload(login(), data)
    assert response.status_code == 422 and message in response.json()["detail"]
    assert not gemini.calls


def test_score_uses_the_submitted_weights_and_rescales():
    profile = ResumeProfile(**PROFILE)
    full = ranking.score(profile, Job(title="Python Developer", skills=["Python", "Go"], min_years=4, description="B.Tech"))
    # skills 1/2, experience years 2/4 (a matching title cannot raise it), qualifications (degree 1 + projects 1/2) / 2
    assert full["parts"] == {"skills": 50, "experience": 50, "qualifications": 75}
    assert full["score"] == round(0.5 * 50 + 0.3 * 50 + 0.2 * 75)
    bare = ranking.score(ResumeProfile(skills=["React"]), Job(title="Python role"))
    assert bare["parts"] == {"skills": 0} and bare["score"] == 0
    assert ranking.score(ResumeProfile(), Job(title="Clerk"))["score"] is None


def test_too_much_experience_is_not_ranked_first():
    fresher = ResumeProfile(headline="Junior Python Developer", skills=["Python"])
    found = [Job(title="Senior AI Engineer", min_years=8), Job(title="AI Lead", min_years=5), Job(title="AI Engineer"), Job(title="AI Intern", min_years=0)]
    assert [c["title"] for c in ranking.rank(fresher, found)] == ["AI Intern", "AI Engineer", "AI Lead", "Senior AI Engineer"]
    found = [Job(title="Senior Python Developer", min_years=8, skills=["Python"]), Job(title="Python Intern", min_years=0, skills=["Python", "SQL"])]
    assert [c["title"] for c in ranking.rank(fresher, found)] == ["Python Intern", "Senior Python Developer"]


def test_similar_skill_names_are_not_confused():
    assert ranking.job_skills(Job(title="JavaScript and C++ developer, ReactJS")) == {"javascript", "c++", "react"}


@pytest.mark.parametrize("raw", [
    '{"data": {"results": [{"title": "Dev", "url": "https://x.test"}]}}',
    '[{"role": "Dev", "apply_url": "https://x.test", "company": {"name": "A"}}]'])
def test_other_portal_formats(raw):
    from types import SimpleNamespace
    result = SimpleNamespace(structured_content=None, content=[SimpleNamespace(text=raw)])
    assert (jobs.parse(result)[0].title, jobs.parse(result)[0].link) == ("Dev", "https://x.test")
    with pytest.raises(jobs.JobsUnavailable):
        jobs.parse(SimpleNamespace(structured_content=None, content=[SimpleNamespace(text="<html>Error</html>")]))


def test_real_portal_text_format():
    from types import SimpleNamespace
    text = """Here are jobs matching your resume's skills and experience:

1. **AI Automation Engineer** at DataBeat
   Experience: 0-3 yrs | Location: Hyderabad, India | India | Skills: Python, SQL, LLMS
   Apply: https://alumnx.com/jobs/7896e8d9

2. **ML Content Engineer (Intern)**
   Mode: office | Location: Delhi, India | Bengaluru, India | Experience: Fresher
   Apply: https://alumnx.com/jobs/28d7fca5
"""
    first, second = jobs.parse(SimpleNamespace(structured_content=None, content=[SimpleNamespace(text=text)]))
    assert first == Job(title="AI Automation Engineer", company="DataBeat", location="Hyderabad, India | India", experience="0-3 yrs", min_years=0,
                        skills=["Python", "SQL", "LLMS"], link="https://alumnx.com/jobs/7896e8d9")
    assert second == Job(title="ML Content Engineer (Intern)", location="Delhi, India | Bengaluru, India", experience="Fresher", mode="office", min_years=0,
                         link="https://alumnx.com/jobs/28d7fca5")


def test_phrase_without_results_is_retried_with_the_skill_only(gemini, portal, login):
    portal.no_match = ("Python developer",)
    gemini.tool("search_jobs_by_keyword", keyword="Python developer")
    message = ask(login(), "python developer jobs").json()["message"]
    assert portal.received == [("keyword", "Python developer"), ("keyword", "Python")]
    assert 'jobs for "Python"' in message["content"] and len(message["payload"]["jobs"]) == 3


def test_keyword_jobs_get_skills_from_the_resume_search(gemini, portal, login):
    client = login()
    queue_resume(gemini)
    upload(client, pdf(RESUME))
    full = {"title": "Engineer A", "link": "https://jobs.test/a", "skills": ["Python", "SQL"], "experience": "1-2 yrs"}
    portal.resume_jobs = [full]
    portal.jobs = [{"title": "Lead Scientist", "link": "https://jobs.test/b", "experience": "8+ yrs"}, full | {"skills": []}]
    gemini.tool("search_jobs_by_keyword", keyword="engineer")
    gemini.text('{"reasons": [{"job_number": 1, "reason": "You know both skills."}]}')
    cards = ask(client, "engineer jobs").json()["message"]["payload"]["jobs"]
    assert [c["title"] for c in cards] == ["Engineer A", "Lead Scientist"]
    assert cards[0]["matched"] == ["Python", "SQL"] and cards[0]["reason"] == "You know both skills."
    assert cards[1]["score"] is None and "reason" not in cards[1] and cards[1]["experience"] == "8+ yrs"


CITY_JOBS = [{"title": "React Dev", "company": "A", "location": "Bengaluru, India", "link": "https://jobs.test/a"},
             {"title": "React Lead", "company": "B", "location": "Hyderabad, India", "mode": "hybrid", "link": "https://jobs.test/b"}]


def test_location_is_respected(gemini, portal, login):
    client = login()
    portal.jobs = CITY_JOBS
    for place, titles, text in (("Hyderabad", ["React Lead"], 'I found 1 job for "React" in Hyderabad.'),
                                ("Bangalore", ["React Dev"], 'I found 1 job for "React" in Bangalore.'),
                                ("Chennai", ["React Dev", "React Lead"], 'no jobs for "React" in Chennai. I found 2 jobs in other places.')):
        gemini.tool("search_jobs_by_keyword", keyword="React", location=place)
        payload = ask(client, "react jobs").json()["message"]["payload"]
        assert [c["title"] for c in payload["jobs"]] == titles and text in payload["text"]


def test_gemini_sees_the_jobs_already_shown(gemini, portal, login):
    client = login()
    portal.jobs = CITY_JOBS
    gemini.tool("search_jobs_by_keyword", keyword="React")
    conversation_id = ask(client, "react jobs").json()["conversation_id"]
    gemini.text("The second one, React Lead.")
    ask(client, "Which of these are in Hyderabad?", conversation_id)
    history = gemini.calls[-1].contents[1].parts[0].text
    assert "2. React Lead | B | Hyderabad, India | hybrid" in history
    assert SHOWN_JOBS_NOTE not in gemini.calls[0].contents[-1].parts[0].text
    assert SHOWN_JOBS_NOTE in gemini.calls[-1].contents[-1].parts[0].text
    assert len(portal.received) == 1


def test_weak_matches_are_not_called_best(gemini, portal, login):
    gemini.text(ResumeProfile(**PROFILE).model_dump_json())
    gemini.text('{"reasons": []}')
    portal.jobs = [{"title": "Data Role", "skills": ["Python", "Scala", "Hadoop", "Hive"], "link": "https://jobs.test/a"}]
    payload = upload(login(), pdf(RESUME)).json()["message"]["payload"]
    assert payload["jobs"][0]["score"] < ranking.STRONG and "None is a strong match" in payload["text"]
