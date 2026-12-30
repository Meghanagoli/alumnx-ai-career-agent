"""Usage limits. Every check here runs before a Gemini call is made."""
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass

from . import db
from .auth import User
from .config import get_settings


class LimitReached(Exception):
    """The message is safe to show to the user."""


@dataclass
class Context:
    """Identifies one user request across all of its logged calls."""
    query_id: str
    user_id: str | None
    conversation_id: str | None = None
    limit_factor: int = 1


_ip_hits: dict[str, deque] = defaultdict(deque)
_ip_lock = threading.Lock()


def check_ip(ip: str) -> None:
    """In memory, because the app runs as a single instance."""
    now = time.monotonic()
    with _ip_lock:
        if len(_ip_hits) > 5000:
            for key in [k for k, v in _ip_hits.items() if not v or v[-1] < now - 60]:
                del _ip_hits[key]
        hits = _ip_hits[ip]
        while hits and hits[0] < now - 60:
            hits.popleft()
        if len(hits) >= get_settings().ip_requests_per_minute:
            raise LimitReached("Too many requests from your network. Please wait a minute.")
        hits.append(now)


def start_request(ctx: Context, user: User, kind: str = "request") -> None:
    """Records the request, then counts it, so parallel requests cannot slip past the limit."""
    s, f = get_settings(), ctx.limit_factor
    db.log(ctx, kind, "received")
    used = db.row(
        """select count(*) filter (where created_at > now() - interval '1 minute') as minute,
                  count(*) as day, count(*) filter (where kind = 'resume') as resumes
           from call_logs where user_id = %s and kind in ('request', 'resume')
             and created_at > now() - interval '1 day'""", user.id)
    message = None
    if used["minute"] > s.user_messages_per_minute * f:
        message = "You are sending messages too quickly. Please wait a minute."
    elif used["day"] > s.user_messages_per_day * f:
        message = "You have reached today's message limit. Please come back tomorrow."
    elif kind == "resume" and used["resumes"] > s.user_resumes_per_day * f:
        message = "You have reached today's resume upload limit. Please come back tomorrow."
    if message:
        db.log(ctx, "blocked", "request_limit", ok=False)
        raise LimitReached(message)


def check_budget(ctx: Context, estimated_tokens: int, estimated_cost_usd: float) -> None:
    s = get_settings()
    used = db.row(
        """select coalesce(sum(cost_usd), 0)::float as cost,
                  coalesce(sum(input_tokens + output_tokens) filter (where user_id = %s), 0)::int as tokens
           from call_logs where kind = 'gemini' and created_at > now() - interval '1 day'""", ctx.user_id)
    if (used["cost"] + estimated_cost_usd) * s.inr_per_usd > s.app_cost_per_day_inr:
        db.log(ctx, "blocked", "app_cost_limit", ok=False)
        raise LimitReached("The assistant has reached its daily usage limit. Please try again tomorrow.")
    if ctx.user_id and used["tokens"] + estimated_tokens > s.user_tokens_per_day * ctx.limit_factor:
        db.log(ctx, "blocked", "user_token_limit", ok=False)
        raise LimitReached("You have reached today's usage limit. Please come back tomorrow.")
