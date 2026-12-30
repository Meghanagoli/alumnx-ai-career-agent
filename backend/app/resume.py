"""Reads resumes in memory. The file and its text are never stored or logged."""
import io
import re
import zipfile

import docx
import pymupdf
from google.genai import types
from pydantic import BaseModel, Field, ValidationError

from . import db, llm
from .limits import Context
from .prompts import RESUME_PROMPT

MAX_CHARS = 15_000
MAX_PAGES = 10
MAX_UNZIPPED = 50 * 1024 * 1024


class ResumeError(Exception):
    """The message is safe to show to the user."""


class Experience(BaseModel):
    title: str = ""
    summary: str = ""


class Education(BaseModel):
    degree: str = ""
    field: str = ""


class Project(BaseModel):
    name: str = ""
    skills: list[str] = Field(default_factory=list)


class ResumeProfile(BaseModel):
    headline: str = ""
    total_years: float = 0
    skills: list[str] = Field(default_factory=list)
    experience: list[Experience] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)

    def search_text(self) -> str:
        """Sent to the jobs portal instead of the resume, so no contact details leave the app."""
        lines = [self.headline, f"Experience: {self.total_years:g} years", "Skills: " + ", ".join(self.skills)]
        lines += [f"{e.title}: {e.summary}" for e in self.experience]
        lines += [f"Education: {e.degree} {e.field}" for e in self.education]
        lines += [f"Project: {p.name} ({', '.join(p.skills)})" for p in self.projects]
        return "\n".join(line for line in lines if line.strip())


def _pdf(data: bytes) -> str:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        if doc.needs_pass:
            raise ResumeError("This PDF is password protected. Please upload an unlocked copy.")
        return "\n".join(doc[i].get_text() for i in range(min(len(doc), MAX_PAGES)))


def _docx(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if sum(f.file_size for f in archive.infolist()) > MAX_UNZIPPED:
            raise ResumeError("This file is too large to read.")
    document = docx.Document(io.BytesIO(data))
    lines = [p.text for p in document.paragraphs]
    # Many resume templates put their content in tables.
    lines += [cell.text for table in document.tables for r in table.rows for cell in r.cells]
    return "\n".join(lines)


def read_text(data: bytes) -> str:
    """Trusts the file's content, not its name."""
    if data.startswith(b"%PDF"):
        reader = _pdf
    elif data.startswith(b"PK"):
        reader = _docx
    else:
        raise ResumeError("Please upload your resume as a PDF or DOCX file.")
    try:
        text = reader(data)
    except ResumeError:
        raise
    except Exception as error:
        raise ResumeError("I could not open this file. Please check it and try again.") from error
    text = re.sub(r"[ \t]+", " ", text).strip()
    if len(text) < 100:
        raise ResumeError("I could not find enough text in this file. If it is a scanned image, please upload a text version.")
    # Contact details are not needed for matching.
    text = re.sub(r"\S+@\S+\.\S+", "[email]", text)
    text = re.sub(r"\+?\d[\d ()-]{8,}\d", lambda m: "[phone]" if len(re.sub(r"\D", "", m[0])) >= 10 and not re.search(r"(19|20)\d\d\s*-\s*(19|20)\d\d", m[0]) else m[0], text)
    return text[:MAX_CHARS]


def extract_profile(ctx: Context, text: str) -> ResumeProfile:
    contents = [types.UserContent(f"<resume>\n{text}\n</resume>")]
    response = llm.generate(ctx, "resume_extraction", contents, 2000, system_instruction=RESUME_PROMPT,
                            response_mime_type="application/json", response_schema=ResumeProfile)
    try:
        profile = ResumeProfile.model_validate_json(response.text or "")
    except ValidationError as error:
        raise llm.AIUnavailable from error
    if not profile.skills and not profile.experience:
        raise ResumeError("This does not look like a resume. Please upload a resume with your skills or experience.")
    return profile


def save_profile(user_id: str, profile: ResumeProfile) -> None:
    db.run("""insert into resume_profiles (user_id, profile) values (%s, %s)
              on conflict (user_id) do update set profile = excluded.profile, updated_at = now()""",
           user_id, db.Jsonb(profile.model_dump()))


def load_profile(user_id: str) -> ResumeProfile | None:
    saved = db.row("select profile from resume_profiles where user_id = %s", user_id)
    return ResumeProfile.model_validate(saved["profile"]) if saved else None
