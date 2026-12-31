"""One-time setup: python -m scripts.ingest_kb "path/to/knowledge-base.pdf" [--preview]"""
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor

from app import db, llm
from app.chunking import chunk_pdf, tokens
from app.knowledge import _vector
from app.limits import Context


def main(path: str, preview: bool) -> None:
    chunks = chunk_pdf(path)
    print(f"{len(chunks)} chunks, largest about {max(tokens(c.content) for c in chunks)} tokens")
    if preview:
        for c in chunks:
            print(f"\n--- page {c.page} | {c.section}\n{c.content}")
        return
    ctx = Context(query_id=str(uuid.uuid4()), user_id=None)
    with ThreadPoolExecutor(5) as workers:
        vectors = list(workers.map(lambda c: _vector(llm.embed_document(ctx, c.section, c.content)), chunks))
    db.flush(ctx)
    ready = [(c.section, c.page, c.content, v) for c, v in zip(chunks, vectors)]
    # Replaced in one transaction, so a failure keeps the old Knowledge Base.
    with db.pool().connection() as conn, conn.transaction():
        conn.execute("delete from kb_chunks")
        conn.execute("delete from answer_cache")
        conn.cursor().executemany("insert into kb_chunks (section, page, content, embedding) values (%s, %s, %s, %s::vector)", ready)
    print("Knowledge Base stored. The answer cache was cleared.")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    args = [a for a in sys.argv[1:] if a != "--preview"]
    if len(args) != 1:
        sys.exit(__doc__)
    main(args[0], "--preview" in sys.argv)
