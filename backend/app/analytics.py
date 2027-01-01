"""Dashboard data, and AI sentiment for conversations without a human rating."""
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from google.genai import types
from pydantic import BaseModel, ValidationError

from . import db, llm
from .agent import usage
from .auth import User
from .config import get_settings
from .limits import Context
from .prompts import SENTIMENT_PROMPT

BATCH = 10


class Sentiment(BaseModel):
    sentiment: Literal["happy", "neutral", "not_happy"]
    reason: str


def refresh_sentiment() -> dict:
    """Evaluates only new or changed conversations that have no human rating."""
    pending = db.rows(
        """select c.id, c.user_id, max(m.id) as last_id, count(*) over () as total
           from conversations c join messages m on m.conversation_id = c.id
           left join ai_sentiment s on s.conversation_id = c.id
           where not exists (select 1 from human_feedback h where h.conversation_id = c.id)
           group by c.id, s.last_message_id
           having s.last_message_id is null or max(m.id) > s.last_message_id
           order by max(m.id) desc limit %s""", BATCH)
    done = 0
    for item in pending:
        messages = db.rows("select role, content from messages where conversation_id = %s order by id desc limit 12", item["id"])[::-1]
        text = "\n".join(f"{m['role']}: {m['content'][:300]}" for m in messages)
        # No user_id, so this does not use up the user's own limit.
        ctx = Context(query_id=str(uuid.uuid4()), user_id=None, conversation_id=str(item["id"]))
        try:
            response = llm.generate(ctx, "sentiment", [types.UserContent(f"<conversation>\n{text}\n</conversation>")], 120,
                                    system_instruction=SENTIMENT_PROMPT, response_mime_type="application/json", response_schema=Sentiment)
            result = Sentiment.model_validate_json(response.text or "")
        except llm.AIUnavailable:
            break
        except ValidationError:
            continue
        finally:
            db.flush(ctx)
        db.run("""insert into ai_sentiment (conversation_id, sentiment, reason, last_message_id) values (%s, %s, %s, %s)
                  on conflict (conversation_id) do update set sentiment = excluded.sentiment, reason = excluded.reason,
                    last_message_id = excluded.last_message_id, created_at = now()""",
               item["id"], result.sentiment, result.reason[:200], item["last_id"])
        done += 1
    return {"evaluated": done, "remaining": (pending[0]["total"] if pending else 0) - done}


def _since(days: int | None) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days) if days else datetime(2000, 1, 1, tzinfo=timezone.utc)


def _with_inr(items: list[dict]) -> list[dict]:
    return [i | {"cost_inr": i["cost_usd"] * get_settings().inr_per_usd} for i in items]


def _failed(where: str, limit: int, *args) -> list[dict]:
    """Questions that got no reply, newest first, with the tokens they still used."""
    return _with_inr(db.rows(
        f"""select f.query_id, f.created_at, f.detail->>'question' as question, f.detail->>'reason' as reason,
                   coalesce(sum(g.input_tokens), 0)::int as input_tokens, coalesce(sum(g.output_tokens), 0)::int as output_tokens,
                   coalesce(sum(g.cost_usd), 0)::float as cost_usd
            from call_logs f left join call_logs g on g.query_id = f.query_id and g.kind = 'gemini'
            where f.kind = 'request' and f.stage = 'failed' and {where}
            group by f.id order by f.id desc limit %s""", *args, limit))


def overview(days: int | None = None) -> dict:
    """Everything that happened in the last `days` days, or since the start. A chat counts if it was active in that time."""
    since = _since(days)
    totals = db.row(
        """select (select count(*) from conversations where updated_at > %s)::int as conversations,
                  (select count(distinct user_id) from conversations where updated_at > %s)::int as users,
                  (select count(*) from messages where role = 'user' and created_at > %s)::int as questions,
                  (select count(*) from messages where role = 'assistant' and payload->>'answered' = 'false' and created_at > %s)::int as unanswered,
                  coalesce(sum(input_tokens), 0)::int as input_tokens, coalesce(sum(output_tokens), 0)::int as output_tokens,
                  coalesce(sum(cost_usd), 0)::float as cost_usd
           from call_logs where kind = 'gemini' and created_at > %s""", *[since] * 5)
    health = db.row(
        """select count(*) filter (where kind = 'blocked')::int as blocked, count(*) filter (where kind = 'cache')::int as cache_hits,
                  count(*) filter (where kind = 'request' and stage = 'failed')::int as failed,
                  count(*) filter (where not ok and kind in ('gemini', 'mcp'))::int as errors,
                  coalesce(avg(latency_ms) filter (where kind = 'gemini' and ok), 0)::int as avg_gemini_ms from call_logs where created_at > %s""", since)
    return {
        "totals": _with_inr([totals])[0], "health": health, "failed": _failed("f.created_at > %s", 10, since),
        "categories": db.rows("""select coalesce(category, 'other') as category, count(*)::int as count from messages
                                 where role = 'user' and created_at > %s group by 1 order by 2 desc""", since),
        "human_feedback": db.rows("select rating as sentiment, count(*)::int as count from human_feedback where created_at > %s group by 1", since),
        # A later human rating takes over, so that conversation is no longer counted here.
        "ai_sentiment": db.rows("""select sentiment, count(*)::int as count from ai_sentiment s join conversations c on c.id = s.conversation_id
                                   where c.updated_at > %s and not exists
                                   (select 1 from human_feedback h where h.conversation_id = s.conversation_id) group by 1""", since),
        "sources": db.row("""select count(*) filter (where rated)::int as human, count(*) filter (where not rated and judged)::int as ai,
                                    count(*) filter (where not rated and not judged)::int as none
                             from (select exists (select 1 from human_feedback h where h.conversation_id = c.id) as rated,
                                          exists (select 1 from ai_sentiment s where s.conversation_id = c.id) as judged
                                   from conversations c where c.updated_at > %s) chats""", since),
        "stages": _with_inr(db.rows("""select stage, count(*)::int as calls, sum(input_tokens)::int as input_tokens,
                                       sum(output_tokens)::int as output_tokens, sum(cost_usd)::float as cost_usd
                                       from call_logs where kind = 'gemini' and created_at > %s group by 1 order by 5 desc""", since)),
        # Days in Indian time, from the first day with any use. Days without use are shown as zero.
        "daily": _with_inr(db.rows(
            """with used as (select (created_at at time zone interval '5 hours 30 minutes')::date as day, input_tokens + output_tokens as tokens, cost_usd
                             from call_logs where kind = 'gemini' and created_at > %s)
               select to_char(d, 'YYYY-MM-DD') as day, coalesce(sum(tokens), 0)::int as tokens, coalesce(sum(cost_usd), 0)::float as cost_usd
               from generate_series((select min(day) from used), (now() at time zone interval '5 hours 30 minutes')::date, interval '1 day') d
               left join used on used.day = d::date group by d order by d""", since)),
    }


def conversations(limit: int, offset: int, days: int | None = None) -> list[dict]:
    return _with_inr(db.rows(
        """select c.id, c.title, c.updated_at,
                  (select count(*) from messages m where m.conversation_id = c.id and role = 'user')::int as questions,
                  (select coalesce(sum(input_tokens + output_tokens), 0) from call_logs l where l.conversation_id = c.id and kind = 'gemini')::int as tokens,
                  (select coalesce(sum(cost_usd), 0) from call_logs l where l.conversation_id = c.id and kind = 'gemini')::float as cost_usd,
                  coalesce(h.rating, s.sentiment) as sentiment,
                  case when h.rating is not null then 'human' when s.sentiment is not null then 'ai' end as source
           from conversations c left join ai_sentiment s on s.conversation_id = c.id
           left join lateral (select rating from human_feedback f where f.conversation_id = c.id order by created_at desc limit 1) h on true
           where c.updated_at > %s order by c.updated_at desc limit %s offset %s""", _since(days), limit, offset))


def conversation(conversation_id: str) -> dict | None:
    head = db.row("select id, title, created_at, updated_at from conversations where id = %s", conversation_id)
    if not head:
        return None
    return head | {
        "messages": db.rows("""select m.id, m.query_id, m.role, m.content, m.category, m.payload, m.created_at, h.rating
                               from messages m left join human_feedback h on h.message_id = m.id
                               where m.conversation_id = %s order by m.id""", conversation_id),
        "ai_sentiment": db.row("select sentiment, reason, created_at from ai_sentiment where conversation_id = %s", conversation_id),
        "calls": _with_inr(db.rows("""select query_id, kind, stage, model, input_tokens, output_tokens, cost_usd::float as cost_usd,
                                      latency_ms, ok, detail, created_at from call_logs
                                      where conversation_id = %s and kind not in ('request', 'resume') order by id""", conversation_id)),
        "usage": usage("conversation_id", conversation_id),
        "failed": _failed("f.conversation_id = %s", 100, conversation_id),
    }


def user_messages(user: User, conversation_id: str) -> list[dict]:
    found = db.rows("""select m.id, m.role, m.content, m.category, m.payload, m.created_at, h.rating,
                         case when m.role = 'assistant' then (select json_build_object(
                           'input_tokens', coalesce(sum(input_tokens), 0), 'output_tokens', coalesce(sum(output_tokens), 0),
                           'cost_usd', coalesce(sum(cost_usd), 0)::float, 'cost_inr', coalesce(sum(cost_usd), 0)::float * %s)
                           from call_logs l where l.query_id = m.query_id and kind = 'gemini') end as usage
                       from messages m join conversations c on c.id = m.conversation_id
                       left join human_feedback h on h.message_id = m.id
                       where c.id = %s and c.user_id = %s order by m.id""", get_settings().inr_per_usd, conversation_id, user.id)
    return found
