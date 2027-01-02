import json
import logging
from collections.abc import Iterator
from typing import Literal
from uuid import UUID

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import agent, analytics, db
from .auth import User, current_user
from .config import get_settings
from .limits import LimitReached, check_ip
from .llm import AIUnavailable
from .resume import ResumeError

logger = logging.getLogger("uvicorn.error")
app = FastAPI(title="Alumnx AI Knowledge and Career Agent")
app.add_middleware(
    CORSMiddleware, allow_origins=[o.strip() for o in get_settings().frontend_origins.split(",") if o.strip()],
    allow_methods=["GET", "POST", "DELETE"], allow_headers=["X-Visitor-Id", "Content-Type"])


def visitor_ip(request: Request) -> str:
    # Render puts the visitor's address first. It can be faked, so the daily cost limit is the main protection.
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return forwarded or (request.client.host if request.client else "unknown")


def ip_limit(request: Request) -> None:
    check_ip(visitor_ip(request))


def dashboard_limit(request: Request) -> None:
    # Counted apart from the chat, so looking at the dashboard never blocks a question.
    check_ip(f"dashboard {visitor_ip(request)}")


@app.exception_handler(LimitReached)
def limit_reached(_, error: LimitReached):
    return JSONResponse({"detail": str(error)}, 429)


@app.exception_handler(ResumeError)
def resume_error(_, error: ResumeError):
    return JSONResponse({"detail": str(error)}, 422)


@app.exception_handler(AIUnavailable)
def ai_unavailable(_, error: AIUnavailable):
    logger.warning("Gemini call failed: %s", type(error.__cause__).__name__)
    return JSONResponse({"detail": str(error)}, 503)


@app.exception_handler(agent.NotFound)
def not_found(_, error):
    return JSONResponse({"detail": "Conversation not found."}, 404)


def respond(request: Request, steps: agent.Steps):
    """Sends progress lines while the agent works if the client asks for them, or else only the finished reply."""
    if "application/x-ndjson" not in request.headers.get("accept", ""):
        return agent.last(steps)
    # The first step checks the limits, so those errors still get a normal error response.
    first = next(steps)

    def lines() -> Iterator[str]:
        try:
            yield json.dumps({"status": first}) + "\n"
            for step in steps:
                yield json.dumps(jsonable_encoder({"status": step} if isinstance(step, str) else {"result": step})) + "\n"
        except (LimitReached, ResumeError, AIUnavailable) as error:
            yield json.dumps({"error": str(error)}) + "\n"
        except Exception:
            logger.exception("Request failed")
            yield json.dumps({"error": "Something went wrong. Please try again."}) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"X-Accel-Buffering": "no"})


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=get_settings().max_message_chars)
    conversation_id: UUID | None = None
    # True when the user opened an old chat from the list, so it continues even after a long gap.
    continue_old: bool = False


class FeedbackRequest(BaseModel):
    message_id: int
    rating: Literal["happy", "neutral", "not_happy"]


@app.get("/api/health")
def health():
    db.row("select 1 as ok")
    return {"status": "ok"}


@app.get("/api/me")
def me(user: User = Depends(current_user)):
    profile = db.row("select updated_at from resume_profiles where user_id = %s", user.id)
    return {"resume_updated_at": profile and profile["updated_at"]}


@app.delete("/api/resume")
def delete_resume(user: User = Depends(current_user)):
    db.run("delete from resume_profiles where user_id = %s", user.id)
    return {"deleted": True}


@app.get("/api/conversations")
def conversations(user: User = Depends(current_user)):
    return db.rows("""select id, title, updated_at, updated_at > now() - %s * interval '1 hour' as is_open
                      from conversations where user_id = %s order by updated_at desc limit 100""", get_settings().session_gap_hours, user.id)


@app.get("/api/conversations/{conversation_id}")
def conversation(conversation_id: UUID, user: User = Depends(current_user)):
    messages = analytics.user_messages(user, str(conversation_id))
    if not messages:
        raise agent.NotFound
    return {"messages": messages, "conversation_usage": agent.usage("conversation_id", str(conversation_id))}


@app.delete("/api/conversations/{conversation_id}")
def delete_conversation(conversation_id: UUID, user: User = Depends(current_user)):
    """Messages and ratings go with the chat. Token and cost logs stay, so deleting chats does not reset the limits."""
    deleted = db.row(
        """with chat as (delete from conversations where id = %s and user_id = %s returning id),
                logs as (update call_logs set detail = detail || '{"question": "Deleted by the user"}'
                         where conversation_id in (select id from chat) and detail ? 'question')
           select id from chat""", conversation_id, user.id)
    if not deleted:
        raise agent.NotFound
    return {"deleted": True}


@app.post("/api/chat", dependencies=[Depends(ip_limit)])
def chat(request: Request, body: ChatRequest, user: User = Depends(current_user)):
    text = body.message.strip()
    if not text:
        raise HTTPException(422, "Please type a message.")
    return respond(request, agent.chat_steps(user, text, body.conversation_id and str(body.conversation_id), body.continue_old))


@app.post("/api/resume", dependencies=[Depends(ip_limit)])
def upload_resume(request: Request, file: UploadFile = File(), conversation_id: UUID | None = Form(None),
                  continue_old: bool = Form(False), message: str = Form("", max_length=get_settings().max_message_chars),
                  user: User = Depends(current_user)):
    limit = get_settings().max_resume_bytes
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise ResumeError(f"Please upload a file smaller than {limit // (1024 * 1024)} MB.")
    return respond(request, agent.resume_steps(user, file.filename or "resume", data, conversation_id and str(conversation_id),
                                               continue_old, message.strip()))


@app.post("/api/feedback")
def feedback(body: FeedbackRequest, user: User = Depends(current_user)):
    saved = db.row(
        """insert into human_feedback (message_id, conversation_id, rating)
           select m.id, c.id, %s from messages m join conversations c on c.id = m.conversation_id
           where m.id = %s and m.role = 'assistant' and c.user_id = %s
           on conflict (message_id) do update set rating = excluded.rating, created_at = now() returning rating""",
        body.rating, body.message_id, user.id)
    if not saved:
        raise HTTPException(404, "Message not found.")
    return saved


# The dashboard is open to everyone and shows all chats.
@app.get("/api/analytics/overview", dependencies=[Depends(dashboard_limit)])
def analytics_overview(days: int | None = Query(None, ge=1, le=365)):
    return analytics.overview(days)


@app.post("/api/analytics/refresh", dependencies=[Depends(dashboard_limit)])
def analytics_refresh():
    return analytics.refresh_sentiment()


@app.get("/api/analytics/conversations", dependencies=[Depends(dashboard_limit)])
def analytics_conversations(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0), days: int | None = Query(None, ge=1, le=365)):
    return analytics.conversations(limit, offset, days)


@app.get("/api/analytics/conversations/{conversation_id}", dependencies=[Depends(dashboard_limit)])
def analytics_conversation(conversation_id: UUID):
    found = analytics.conversation(str(conversation_id))
    if not found:
        raise agent.NotFound
    return found
