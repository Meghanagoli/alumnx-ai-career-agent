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
    # Used so far by this request, and by everyone in the last 24 hours when it started.
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0
    day_cost: float | None = None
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
                  coalesce(sum(cost_usd), 0)::float as cost
           from call_logs where created_at > now() - interval '1 day'""", ctx.user_id)
    ctx.day_cost = used["cost"]
    return used


def start_request(ctx: Context, kind: str = "request") -> None:
    """Records the request, then counts it, so parallel requests cannot slip past the limit."""
    db.run("insert into call_logs (query_id, conversation_id, user_id, kind, stage) values (%s, %s, %s, %s, 'received')",
           ctx.query_id, ctx.conversation_id, ctx.user_id, kind)
    if _load_usage(ctx)["minute"] > get_settings().user_messages_per_minute:
        db.log(ctx, "blocked", "request_limit", ok=False)
        raise LimitReached("You are sending messages too quickly. Please wait a minute.")


def check_budget(ctx: Context, estimated_cost_usd: float) -> None:
    """Runs before every Gemini call. The day's cost is read once per request, then this request's own cost is added."""
    s = get_settings()
    if ctx.day_cost is None:
        _load_usage(ctx)
    if (ctx.day_cost + ctx.cost_usd + estimated_cost_usd) * s.inr_per_usd > s.app_cost_per_day_inr:
        db.log(ctx, "blocked", "app_cost_limit", ok=False)
        raise LimitReached("The assistant has reached its daily usage limit. Please try again tomorrow.")
