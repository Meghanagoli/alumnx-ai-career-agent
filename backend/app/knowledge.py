"""Hybrid Knowledge Base search and the answer cache."""
import hashlib
import re
import time

from . import db, llm
from .config import get_settings
from .limits import Context

CANDIDATES = 15


def _vector(values: list[float]) -> str:
    return "[" + ",".join(f"{v:.7f}" for v in values) + "]"


def combine(vector_ids: list[int], keyword_ids: list[int], k: int = 60) -> list[int]:
    """Reciprocal rank fusion: a chunk ranked high in either list comes out high."""
    scores: dict[int, float] = {}
    for ranking in (vector_ids, keyword_ids):
        for rank, chunk_id in enumerate(ranking, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0) + 1 / (k + rank)
    return sorted(scores, key=scores.get, reverse=True)


def search(ctx: Context, question: str, use_keywords: bool = True) -> list[dict]:
    """Returns the top chunks and the rest of their sections, or an empty list when nothing is relevant."""
    s = get_settings()
    embedding = _vector(llm.embed_query(ctx, question))
    start = time.perf_counter()
    # One query for both searches. In the full-text search any word may match, and ts_rank orders the results.
    found = db.rows(
        """with q as (select %s::vector as v, replace(plainto_tsquery('english', %s)::text, '&', '|')::tsquery as words),
                kb as (select *, count(*) over (partition by section) as pieces from kb_chunks)
           (select 'vector' as search_type, id, section, content, 1 - (embedding <=> v) as similarity, pieces
            from kb, q order by embedding <=> v limit %s)
           union all
           (select 'keyword', id, section, content, 1 - (embedding <=> v), pieces
            from kb, q where search @@ words order by ts_rank(search, words) desc limit %s)""",
        embedding, question, CANDIDATES, CANDIDATES if use_keywords else 0)
    by_vector = [c for c in found if c["search_type"] == "vector"]
    by_keyword = [c for c in found if c["search_type"] == "keyword"]
    chunks = {c["id"]: c for c in by_vector + by_keyword}
    top = [chunks[i] for i in combine([c["id"] for c in by_vector], [c["id"] for c in by_keyword])][: s.top_k]
    # A long section, such as the curriculum, is stored as several chunks. If one is found, the others are added.
    sections = [c["section"] for c in top]
    if any(c["pieces"] > sections.count(c["section"]) for c in top):
        top += db.rows("""select id, section, content, 1 - (embedding <=> %s::vector) as similarity from kb_chunks
                          where section = any(%s) and id <> all(%s)""", embedding, sections, [c["id"] for c in top])
        top.sort(key=lambda c: (sections.index(c["section"]), c["id"]))
    best = max((c["similarity"] for c in by_vector), default=0)
    relevant = best >= s.min_similarity
    db.log(ctx, "retrieval", "hybrid_search" if use_keywords else "vector_search",
           latency_ms=int((time.perf_counter() - start) * 1000), relevant=relevant,
           chunks=[{"id": c["id"], "similarity": round(c["similarity"], 3)} for c in top])
    return top if relevant else []


def cache_key(question: str) -> str:
    return hashlib.sha256(" ".join(re.findall(r"\w+", question.lower())).encode()).hexdigest()


def cached_answer(ctx: Context, question: str) -> dict | None:
    hit = db.row("select answer, sources from answer_cache where key = %s", cache_key(question))
    if hit:
        db.log(ctx, "cache", "answer_cache_hit")
    return hit


def save_answer(question: str, answer: str, sources: list[str]) -> None:
    db.run("insert into answer_cache (key, answer, sources) values (%s, %s, %s) on conflict do nothing",
           cache_key(question), answer, db.Jsonb(sources))


def source_name(section: str) -> str:
    """"3. Programs > 3.2 Mentorship > What is included" becomes "Mentorship: What is included"."""
    parts = [re.sub(r"^\d+(\.\d+)*\.?\s+", "", part) for part in section.split(" > ")]
    return ": ".join(parts[-2:]) if len(parts) > 2 else parts[-1]
