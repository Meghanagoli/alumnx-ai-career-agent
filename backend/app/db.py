from datetime import datetime, timezone

from psycopg import OperationalError
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from .config import create_once, get_settings


@create_once
def pool() -> ConnectionPool:
    # autocommit saves two network round trips per query. Every write here is a single statement,
    # so it still succeeds or fails as a whole.
    # prepare_threshold=None keeps this working behind Supabase's connection pooler.
    return ConnectionPool(
        get_settings().database_url, min_size=1, max_size=5, max_idle=120, open=True,
        kwargs={"row_factory": dict_row, "prepare_threshold": None, "autocommit": True,
                "keepalives": 1, "keepalives_idle": 30})


def _execute(sql: str, args: tuple, fetch: str | None):
    for attempt in (1, 2):
        try:
            with pool().connection() as conn:
                cursor = conn.execute(sql, args)
                return getattr(cursor, fetch)() if fetch else None
        except OperationalError:
            # An idle connection may have been closed by the server. The pool replaces it, so try once more.
            if attempt == 2:
                raise


def rows(sql: str, *args) -> list[dict]:
    return _execute(sql, args, "fetchall")


def row(sql: str, *args) -> dict | None:
    return _execute(sql, args, "fetchone")


def run(sql: str, *args) -> None:
    _execute(sql, args, None)


def log(ctx, kind: str, stage: str, *, model=None, input_tokens=0, output_tokens=0,
        cost_usd=0.0, latency_ms=0, ok=True, **detail) -> None:
    """Adds one step to the request's log. flush() writes them all at once.
    Never pass resume text, retrieved content or secrets in detail."""
    if kind == "gemini":
        ctx.input_tokens += input_tokens
        ctx.output_tokens += output_tokens
        ctx.cost_usd += cost_usd
    ctx.logs.append((ctx.query_id, ctx.conversation_id, ctx.user_id, kind, stage, model, input_tokens, output_tokens,
                     cost_usd, latency_ms, ok, Jsonb(detail), datetime.now(timezone.utc)))


def flush(ctx) -> None:
    if not ctx.logs:
        return
    entries, ctx.logs = ctx.logs, []
    run("""insert into call_logs (query_id, conversation_id, user_id, kind, stage, model, input_tokens, output_tokens,
             cost_usd, latency_ms, ok, detail, created_at) values """
        + ", ".join(["(" + ", ".join(["%s"] * 13) + ")"] * len(entries)), *[value for entry in entries for value in entry])
