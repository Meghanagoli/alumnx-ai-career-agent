"""Shows what the jobs portal returns: python -m scripts.check_mcp "React developer"
Never prints the MCP link."""
import asyncio
import json
import sys

from mcp import Client

from app import jobs


async def main(keyword: str) -> None:
    async with Client(jobs._target()) as client:
        for tool in (await client.list_tools()).tools:
            print(f"{'CAN CALL' if tool.name in jobs.ALLOWED_TOOLS else 'blocked '} {tool.name}")
            if tool.name in jobs.ALLOWED_TOOLS:
                print(json.dumps(tool.input_schema, indent=2))
    sample = "Python developer\nExperience: 2 years\nSkills: Python, FastAPI, React, SQL"
    for tool, preferred, text in (("search_jobs_by_keyword", ("keyword", "query", "search", "term", "text"), keyword),
                                  ("search_jobs_by_resume", ("resume", "text", "content", "profile", "skill", "query"), sample)):
        result = await jobs._call(tool, preferred, text, ["Python", "FastAPI", "React", "SQL"])
        raw = json.dumps(result.structured_content) if result.structured_content else "\n".join(getattr(c, "text", "") for c in result.content)
        print(f"\n=== {tool}: raw result (first 1500 characters)\n{raw[:1500]}")
        try:
            found = jobs.parse(result)
            print(f"--- parsed {len(found)} jobs")
            for job in found[:3]:
                print(job.model_dump_json(indent=2)[:900])
        except jobs.JobsUnavailable as error:
            print(f"--- could not parse: {error}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "Python"))
    except Exception as error:
        while getattr(error, "exceptions", None):
            error = error.exceptions[0]
        sys.exit(f"Could not reach the jobs portal ({type(error).__name__}). Check ALUMNX_MCP_URL in .env.")
