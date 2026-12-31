"""Usage limits. Every check here runs before a Gemini call is made."""
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field

from . import db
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
    # Used so far by this request, and by everyone in the last 24 hours when it started.
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0
    day_tokens: int | None = None
    day_cost: float = 0
    logs: list = field(default_factory=list)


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


def _load_usage(ctx: Context) -> dict:
    used = db.row(
        """select count(*) filter (where user_id = %s::uuid and stage = 'received' and created_at > now() - interval '1 minute') as minute,
                  count(*) filter (where user_id = %s::uuid and stage = 'received') as day,
                  count(*) filter (where user_id = %s::uuid and stage = 'received' and kind = 'resume') as resumes,
                  coalesce(sum(input_tokens + output_tokens) filter (where user_id = %s::uuid and kind = 'gemini'), 0)::int as tokens,
                  coalesce(sum(cost_usd), 0)::float as cost
           from call_logs where created_at > now() - interval '1 day'""", *[ctx.user_id] * 4)
    ctx.day_tokens, ctx.day_cost = used["tokens"], used["cost"]
    return used


def start_request(ctx: Context, kind: str = "request") -> None:
    """Records the request, then counts it, so parallel requests cannot slip past the limit."""
    s, f = get_settings(), ctx.limit_factor
    db.run("insert into call_logs (query_id, conversation_id, user_id, kind, stage) values (%s, %s, %s, %s, 'received')",
           ctx.query_id, ctx.conversation_id, ctx.user_id, kind)
    used = _load_usage(ctx)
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
    """Runs before every Gemini call. The day's usage is read once per request, then this request's own use is added."""
    s = get_settings()
    if ctx.day_tokens is None:
        _load_usage(ctx)
    budget = s.app_cost_per_day_inr * (2 if ctx.limit_factor > 1 else 1)
    if (ctx.day_cost + ctx.cost_usd + estimated_cost_usd) * s.inr_per_usd > budget:
        db.log(ctx, "blocked", "app_cost_limit", ok=False)
        raise LimitReached("The assistant has reached its daily usage limit. Please try again tomorrow.")
    if ctx.user_id and ctx.day_tokens + ctx.input_tokens + ctx.output_tokens + estimated_tokens > s.user_tokens_per_day * ctx.limit_factor:
        db.log(ctx, "blocked", "user_token_limit", ok=False)
        raise LimitReached("You have reached today's usage limit. Please come back tomorrow.")
