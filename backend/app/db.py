from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from .config import create_once, get_settings


@create_once
def pool() -> ConnectionPool:
    # prepare_threshold=None keeps this working behind Supabase's connection pooler.
    return ConnectionPool(
        get_settings().database_url,
        min_size=1,
        max_size=5,
        kwargs={"row_factory": dict_row, "prepare_threshold": None},
        check=ConnectionPool.check_connection,
        open=True,
    )


def rows(sql: str, *args) -> list[dict]:
    with pool().connection() as conn:
        return conn.execute(sql, args).fetchall()


def row(sql: str, *args) -> dict | None:
    with pool().connection() as conn:
        return conn.execute(sql, args).fetchone()


def run(sql: str, *args) -> None:
    with pool().connection() as conn:
        conn.execute(sql, args)


def log(ctx, kind: str, stage: str, *, model=None, input_tokens=0, output_tokens=0,
        cost_usd=0.0, latency_ms=0, ok=True, **detail) -> None:
    """Never pass resume text, retrieved content or secrets in detail."""
    run(
        """insert into call_logs (query_id, conversation_id, user_id, kind, stage, model,
             input_tokens, output_tokens, cost_usd, latency_ms, ok, detail)
           values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        ctx.query_id, ctx.conversation_id, ctx.user_id, kind, stage, model,
        input_tokens, output_tokens, cost_usd, latency_ms, ok, Jsonb(detail),
    )
