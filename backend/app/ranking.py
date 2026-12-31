"""Job match score: 50% skills, 30% experience, 20% qualifications. No LLM."""
import re

from .jobs import Job
from .resume import ResumeProfile

# Match scores, out of 100.
STRONG = 50
POOR = 25
WEIGHTS = {"skills": 0.5, "experience": 0.3, "qualifications": 0.2}

ALIASES = {
    "reactjs": "react", "react.js": "react", "nodejs": "node.js", "node": "node.js", "nextjs": "next.js",
    "postgres": "postgresql", "js": "javascript", "ts": "typescript", "k8s": "kubernetes", "golang": "go",
    "ml": "machine learning", "genai": "generative ai", "gen ai": "generative ai", "llms": "llm", "llm apis": "llm", "vector databases": "vector database",
    "large language models": "llm", "sklearn": "scikit-learn", "amazon web services": "aws",
    "google cloud": "gcp", "google cloud platform": "gcp", "rest api": "rest apis", "restful apis": "rest apis",
    "natural language processing": "nlp", "retrieval-augmented generation": "rag", "tailwindcss": "tailwind",
    "tailwind css": "tailwind", "springboot": "spring boot", "mongo": "mongodb", "model context protocol": "mcp",
}
# Used to find required skills when a job lists none. Ambiguous words such as "go" are left out.
VOCABULARY = """python java javascript typescript react angular vue next.js node.js django flask fastapi
spring boot|html css tailwind sql mysql postgresql mongodb redis aws azure gcp docker kubernetes terraform jenkins
git linux machine learning|deep learning|nlp computer vision|generative ai|llm rag langchain langgraph crewai
hugging face|openai gemini mcp prompt engineering|vector database|pytorch tensorflow scikit-learn pandas numpy spark
kafka airflow power bi|tableau rest apis|graphql microservices selenium figma snowflake c++ c# php ruby kotlin
flutter android ios data analysis|data engineering|statistics mlops devops ci/cd""".replace("\n", " ")
MULTIWORD = ["spring boot", "machine learning", "deep learning", "computer vision", "generative ai", "hugging face",
             "prompt engineering", "vector database", "power bi", "rest apis", "data analysis", "data engineering"]
_rest = VOCABULARY.replace("|", " ")
for _phrase in MULTIWORD:
    _rest = _rest.replace(_phrase, " ")
KNOWN = set(MULTIWORD) | set(_rest.split())
STOP = {"and", "of", "the", "for", "in", "at", "a", "senior", "junior", "lead", "sr", "jr", "intern", "i", "ii", "iii"}
DEGREES = [(4, r"\bph\.?d\b|doctorate"), (3, r"\bm\.?\s?tech\b|\bmaster|\bmba\b|\bmca\b|\bm\.sc?\b"),
           (2, r"\bb\.?\s?tech\b|\bbachelor|\bb\.e\b|\bbca\b|\bb\.sc?\b|\bdegree\b|graduate")]


def canonical(skill: str) -> str:
    skill = re.sub(r"\s+", " ", skill.strip().lower())
    return ALIASES.get(skill, skill)


NAMES = {n.lower(): n for n in (
    "FastAPI SQL MySQL PostgreSQL MongoDB LLM RAG NLP MCP AWS GCP HTML CSS PHP iOS JavaScript TypeScript GraphQL DevOps MLOps CI/CD "
    "PyTorch TensorFlow NumPy LangChain LangGraph CrewAI OpenAI Node.js Next.js scikit-learn pandas AI ML").split()}
NAMES |= {"generative ai": "Generative AI", "rest apis": "REST APIs", "power bi": "Power BI", "ai agents": "AI Agents"}


def display(skill: str, job: Job) -> str:
    """"fastapi" is shown as "FastAPI", or otherwise as the portal wrote it."""
    original = next((s for s in job.skills if canonical(s) == skill), None)
    return NAMES.get(skill) or original or skill.title()


def _mentions(text: str, skill: str) -> bool:
    return re.search(rf"(?<![\w+#.]){re.escape(skill)}(?![\w+#])", text) is not None


def job_skills(job: Job) -> set[str]:
    if job.skills:
        return {canonical(s) for s in job.skills}
    text = f"{job.title} {job.description}".lower()
    aliases = {alias: name for alias, name in ALIASES.items() if len(alias) > 3 and name in KNOWN}
    return {s for s in KNOWN if _mentions(text, s)} | {n for a, n in aliases.items() if _mentions(text, a)}


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z+#]+", text.lower())) - STOP


def _degree(text: str) -> int | None:
    return next((level for level, pattern in DEGREES if re.search(pattern, text, re.I)), None)


def _years_short(profile: ResumeProfile, job: Job) -> float:
    """How many more years the job asks for. If it does not say, it is treated as one year."""
    return 1 if job.min_years is None else max(0, job.min_years - profile.total_years)


def score(profile: ResumeProfile, job: Job) -> dict:
    """Without any known skills there is no score, because experience alone says little about the fit.
    If experience or qualifications are not stated, the other weights are rescaled."""
    have = {canonical(s) for s in profile.skills}
    need = job_skills(job)
    if not need:
        return {"score": None, "parts": {}, "matched": [], "missing": []}
    matched, missing = need & have, need - have
    parts = {"skills": len(matched) / len(need)}

    title = _words(job.title)
    roles = [_words(t) for t in [profile.headline, *(e.title for e in profile.experience)] if t]
    fit = [max((len(title & r) / len(title) for r in roles), default=0)] if title and roles else []
    if job.min_years is not None:
        years = 1.0 if job.min_years <= profile.total_years else profile.total_years / job.min_years
        # A matching title cannot make up for too few years.
        parts["experience"] = min(years, sum([*fit, years]) / len([*fit, years]))
    elif fit:
        parts["experience"] = fit[0]

    qualifications = []
    wanted = _degree(job.description)
    if wanted:
        held = max((_degree(f"{e.degree} {e.field}") or 0 for e in profile.education), default=0)
        qualifications.append(1.0 if held >= wanted else 0.5 if held else 0.0)
    if profile.projects:
        used = {canonical(s) for p in profile.projects for s in p.skills}
        qualifications.append(len(need & used) / len(need))
    if qualifications:
        parts["qualifications"] = sum(qualifications) / len(qualifications)

    weight = sum(WEIGHTS[p] for p in parts)
    total = round(100 * sum(WEIGHTS[p] * v for p, v in parts.items()) / weight)
    return {"score": total, "parts": {p: round(100 * v) for p, v in parts.items()},
            "matched": [display(s, job) for s in sorted(matched)], "missing": [display(s, job) for s in sorted(missing)]}


def card(job: Job, scored: dict | None = None) -> dict:
    data = job.model_dump(include={"title", "company", "location", "link", "experience", "mode"})
    return data | scored if scored else data


def rank(profile: ResumeProfile, jobs: list[Job], top: int = 5) -> list[dict]:
    # Jobs that cannot be scored come last, those that fit the candidate's years first.
    cards = [card(job, score(profile, job)) for job in sorted(jobs, key=lambda job: _years_short(profile, job))]
    # Best score first. Poor matches are only shown when there is nothing else.
    cards = [c for c in cards if c["score"] is None or c["score"] >= POOR] or cards
    # Sorting is stable, so equal scores keep the order above, and otherwise the portal's.
    return sorted(cards, key=lambda c: c["score"] or 0, reverse=True)[:top]
