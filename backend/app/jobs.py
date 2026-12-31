"""Alumnx Jobs MCP client. Only the two search tools can be called."""
import asyncio
import json
import logging
import re
import time

from mcp import Client
from pydantic import BaseModel, Field

from . import db
from .config import get_settings
from .limits import Context

ALLOWED_TOOLS = {"search_jobs_by_resume", "search_jobs_by_keyword"}
TIMEOUT = 30

# HTTP client logs include the full URL, and the MCP link is a secret.
for name in ("httpx", "httpx2", "httpcore", "mcp"):
    logging.getLogger(name).setLevel(logging.ERROR)


class JobsUnavailable(Exception):
    pass


class Job(BaseModel):
    title: str
    company: str = ""
    location: str = ""
    link: str = ""
    description: str = ""
    skills: list[str] = Field(default_factory=list)
    experience: str = ""
    mode: str = ""
    min_years: float | None = None


FIELDS = {
    "title": ("title", "job_title", "jobtitle", "role", "position", "name"),
    "company": ("company", "company_name", "companyname", "organization", "employer"),
    "location": ("location", "job_location", "city", "locations"),
    "link": ("job_link", "link", "url", "job_url", "joburl", "portal_link", "apply_link", "apply_url", "href"),
    "description": ("description", "job_description", "jobdescription", "summary", "details", "requirements"),
    "skills": ("skills", "required_skills", "requiredskills", "skills_required", "tech_stack", "tags"),
    "mode": ("mode", "work_mode", "job_type"),
    "experience": ("experience", "experience_required", "min_experience", "years_of_experience", "experience_level", "yoe"),
}


def _target():
    return get_settings().alumnx_mcp_url


def _pick(schema: dict, preferred: tuple[str, ...], text: str, items: list[str]) -> dict:
    """Fills the tool's main argument, whatever the portal calls it."""
    props = schema.get("properties", {})
    names = [n for word in preferred for n in props if word in n.lower()]
    names += [n for n in schema.get("required", []) if n not in names]
    if not names:
        raise JobsUnavailable("unexpected tool schema")
    main = names[0]
    args = {main: items if props.get(main, {}).get("type") == "array" else text}
    for name in props:
        if name.lower() in ("limit", "max_results", "count", "top_k", "topn"):
            args[name] = 50
    if set(schema.get("required", [])) - set(args):
        raise JobsUnavailable("unexpected tool schema")
    return args


async def _call(tool: str, preferred: tuple[str, ...], text: str, items: list[str]):
    async with Client(_target(), read_timeout_seconds=TIMEOUT) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        if tool not in tools:
            raise JobsUnavailable("tool missing")
        return await client.call_tool(tool, _pick(tools[tool].input_schema, preferred, text, items))


def _find_list(data) -> list[dict] | None:
    """Finds the list of jobs inside whatever wrapper the portal uses."""
    if isinstance(data, list):
        if not data or all(isinstance(d, dict) and any(k.lower() in FIELDS["title"] for k in d) for d in data):
            return data
        return next((found for d in data if (found := _find_list(d)) is not None), None)
    if isinstance(data, dict):
        found = [f for v in data.values() if (f := _find_list(v)) is not None]
        return max(found, key=len) if found else None
    if isinstance(data, str) and data.lstrip()[:1] in ("{", "["):
        try:
            return _find_list(json.loads(data))
        except json.JSONDecodeError:
            return None
    return None


def _text(value) -> str:
    if isinstance(value, dict):
        value = value.get("name") or value.get("title") or ""
    if isinstance(value, list):
        return ", ".join(filter(None, map(_text, value)))
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(value if value is not None else ""))).strip()


def min_years(text: str) -> float | None:
    if re.search(r"\bfreshers?\b", text, re.I):
        return 0
    match = re.search(r"(\d+(?:\.\d+)?)\s*(?:\+|(?:-|–|to)\s*\d+(?:\.\d+)?\+?)?\s*(?:years?|yrs?)", text, re.I)
    return float(match[1]) if match and float(match[1]) <= 30 else None


def normalize(raw: dict) -> Job | None:
    lowered = {k.lower(): v for k, v in raw.items()}
    values = {f: next((lowered[n] for n in names if lowered.get(n) not in (None, "", [])), None) for f, names in FIELDS.items()}
    title, link = _text(values["title"]), str(values["link"] or "").strip()
    if not title:
        return None
    description, experience, skills = _text(values["description"]), values["experience"], values["skills"]
    if isinstance(skills, str):
        skills = re.split(r"[,;|]", skills)
    if isinstance(experience, (int, float)):
        experience = f"{experience:g}+ yrs"
    years = min_years(_text(experience))
    return Job(
        title=title, company=_text(values["company"]), location=_text(values["location"]),
        # Copied exactly as the portal returned it. Anything that is not a web link is dropped.
        link=link if link.startswith(("https://", "http://")) else "",
        description=description[:4000], experience=_text(experience)[:40], mode=_text(values["mode"])[:20], skills=[s for s in map(_text, skills or []) if s],
        min_years=years if years is not None else min_years(description))


def _read_text(text: str) -> list[dict]:
    """Reads the portal's numbered list:
    1. **Title** at Company
       Experience: 2+ yrs | Location: Pune, India | Delhi, India | Skills: Python, SQL
       Apply: https://..."""
    found = []
    for block in re.split(r"^(?=\d+\.\s+\*\*)", text, flags=re.M)[1:]:
        heading, *lines = block.strip().splitlines()
        match = re.match(r"\d+\.\s+\*\*(.+?)\*\*(?:\s+at\s+(.+))?", heading)
        if not match:
            continue
        job = {"title": match[1], "company": match[2]}
        for line in lines:
            # A location can contain " | ", so only split where a new "Name:" starts.
            for part in re.split(r"\s\|\s(?=[A-Z][A-Za-z ]*:\s)", line.strip()):
                name, colon, value = part.partition(":")
                if colon:
                    job[{"apply": "link"}.get(name.lower(), name.lower())] = value.strip()
        found.append(job)
    return found


def parse(result) -> list[Job]:
    sources = [result.structured_content] + [c.text for c in result.content if getattr(c, "text", None)]
    lists = [found for s in sources if s and (found := _find_list(s)) is not None]
    if not lists:
        lists = [found for s in sources if isinstance(s, str) and (found := _read_text(s))]
    if not lists:
        texts = " ".join(s for s in sources if isinstance(s, str)).lower()
        if re.search(r"\b(no|0)\b[\w ]*\bjobs?\b", texts):
            return []
        raise JobsUnavailable("unreadable result")
    jobs, seen = [], set()
    for raw in lists[0]:
        job = normalize(raw)
        key = job and (job.link or f"{job.title}|{job.company}|{job.location}").lower()
        if job and key not in seen:
            seen.add(key)
            jobs.append(job)
    return jobs


def _search(ctx: Context, tool: str, preferred: tuple[str, ...], text: str, items: list[str]) -> list[Job]:
    assert tool in ALLOWED_TOOLS
    start, error, jobs = time.perf_counter(), None, []
    try:
        result = asyncio.run(asyncio.wait_for(_call(tool, preferred, text, items), TIMEOUT + 5))
        if result.is_error:
            raise JobsUnavailable("tool error")
        jobs = parse(result)
    except Exception as caught:
        while isinstance(caught, BaseException) and getattr(caught, "exceptions", None):
            caught = caught.exceptions[0]
        error = caught
    # Only our own messages are logged. Others could contain the MCP link.
    reason = str(error) if isinstance(error, JobsUnavailable) else type(error).__name__ if error else None
    db.log(ctx, "mcp", tool, latency_ms=int((time.perf_counter() - start) * 1000), ok=error is None,
           results=len(jobs), **({"error": reason} if reason else {}))
    if error:
        raise JobsUnavailable(reason) from None
    return jobs


PLACES = {"bangalore": "bengaluru", "gurgaon": "gurugram", "bombay": "mumbai", "madras": "chennai", "calcutta": "kolkata",
          "new delhi": "delhi", "work from home": "remote", "wfh": "remote", "uae": "united arab emirates"}


class Found(BaseModel):
    jobs: list[Job]
    keyword: str = ""
    # False when a place was asked for but only jobs elsewhere were found.
    in_location: bool = True


def in_location(job: Job, place: str) -> bool:
    place = " ".join(place.lower().split())
    text = f"{job.location} {job.mode}".lower()
    for old, new in PLACES.items():
        text = text.replace(old, new)
    return PLACES.get(place, place) in text


def _filter(found: list[Job], place: str) -> list[Job]:
    return [job for job in found if in_location(job, place)] if place else found


def by_resume(ctx: Context, profile, place: str = "") -> Found:
    found = _search(ctx, "search_jobs_by_resume", ("resume", "text", "content", "profile", "skill", "query"),
                    profile.search_text(), profile.skills)
    local = _filter(found, place)
    return Found(jobs=local or found, in_location=bool(local) or not place)


def by_keyword(ctx: Context, keyword: str, place: str = "") -> Found:
    """The portal matches exact phrases and cannot filter by place. "Python developer" can find nothing while
    "Python" finds many, so a search without a result is repeated with the skill only."""
    if place:
        keyword = re.sub(rf"\b(in\s+)?{re.escape(place)}\b", " ", keyword, flags=re.I)
    keyword = " ".join(keyword.split())
    shorter = " ".join(re.sub(r"\b(developers?|engineers?|jobs?|roles?|openings?|positions?)\b", " ", keyword, flags=re.I).split())
    elsewhere = None
    for word in dict.fromkeys(w for w in (keyword, shorter) if w):
        found = _search(ctx, "search_jobs_by_keyword", ("keyword", "query", "search", "term", "text"), word, [word])
        if local := _filter(found, place):
            return Found(jobs=local, keyword=word)
        if found and not elsewhere:
            elsewhere = Found(jobs=found, keyword=word, in_location=False)
    return elsewhere or Found(jobs=[], keyword=keyword)


def add_skills(ctx: Context, found: list[Job], profile) -> list[Job]:
    """The portal's keyword search gives no skills, but its resume search does. Copies them over for the same jobs."""
    if all(job.skills for job in found):
        return found
    try:
        known = {job.link: job for job in by_resume(ctx, profile).jobs if job.link}
    except JobsUnavailable:
        return found
    return [known[job.link].model_copy(update={"mode": job.mode}) if not job.skills and job.link in known else job for job in found]
