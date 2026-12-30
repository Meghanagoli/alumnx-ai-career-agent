# Alumnx AI Knowledge and Career Agent

A WhatsApp-style assistant that answers questions about Alumnx AI Labs from its Knowledge Base, reads a resume, and finds and ranks live jobs from the Alumnx Jobs portal. Admins get a dashboard with satisfaction, tokens and cost.

![Architecture](architecture/flowchart-final.png)

## How it works

1. Gemini reads the message and the last 10 messages, and picks one of three tools: `search_knowledge_base`, `search_jobs_by_resume` or `search_jobs_by_keyword`.
2. **Knowledge Base question:** the backend combines vector search with PostgreSQL full-text search and sends the best 5 chunks to Gemini, which answers only from them. If nothing relevant is found, the agent says so without a second Gemini call.
3. **Resume:** the file is read in memory and never stored. Emails and phone numbers are removed, and Gemini turns the text into a structured profile.
4. **Jobs:** the backend calls the Alumnx Jobs MCP and calculates each match score in Python: 50% skills, 30% experience, 20% qualifications. If a job does not state experience or qualifications, the other weights are rescaled. If the portal lists no skills for a job, it gets no score. Gemini only writes the one-line reasons.
5. **Conversations:** reopening the app continues the last chat. After a gap of more than 6 hours (`SESSION_GAP_HOURS`), the next message starts a new conversation, so old messages are not sent to Gemini. Old chats stay in the history, and the saved resume profile is kept.
6. **Feedback:** a user's rating is saved directly. When an admin refreshes the dashboard, Gemini judges only new or changed chats that have no rating. The two are stored and shown separately.

## Main decisions

| Decision | Reason |
|---|---|
| `gemini-3.1-flash-lite` for all text | Low cost, with tool calling and structured output |
| `gemini-embedding-2`, 768 dimensions, in pgvector | One database for chats, vectors and logs |
| Hybrid search | Vectors find meaning; full-text finds exact names, fees and dates |
| Chunks follow the document's headings | Fee and schedule tables stay whole |
| Job scores in Python, not by the model | The same input always gives the same score |
| Links and scores come from the backend | The model cannot invent or change them |

## Where things are

| File in `backend/app` | What it does |
|---|---|
| `main.py`, `auth.py` | API routes and login checks |
| `agent.py`, `prompts.py` | The agent: tool choice, answers and conversations |
| `knowledge.py`, `chunking.py` | Hybrid search, answer cache and reading the PDF |
| `resume.py`, `jobs.py`, `ranking.py` | Resume profile, Alumnx Jobs MCP and match score |
| `llm.py`, `limits.py` | The only place that calls Gemini, and the usage limits |
| `analytics.py` | Dashboard data and AI sentiment |

## Cost and security

- Every Gemini call is logged with its step, tokens, cost and time. The app shows cost per reply and per chat; the dashboard shows it per step. Embedding tokens are estimated, because the API does not report them.
- Per user: 10 messages a minute, 25 messages, 5 resumes and 150,000 tokens a day. The whole app stops at Rs 10 of Gemini cost a day. These are checked before Gemini is called.
- Repeated Knowledge Base questions are answered from a cache, which is cleared when the Knowledge Base changes.
- Every request checks the Supabase login, and users can open only their own chats.
- `post_job` is not on the list of tools the backend may call.
- Resume text, contact details and secrets are never logged. Resumes and job descriptions are treated as data, not instructions.

## Run it locally

You need Python 3.10+, Node 22+, a free [Supabase](https://supabase.com) project, a Gemini API key and your Alumnx MCP link.

**1. Database:** paste `backend/schema.sql` into the Supabase SQL editor and run it.

**2. Backend**

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate            # macOS or Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env            # macOS or Linux: cp. Then fill in the values.

python -m scripts.ingest_kb "../Copy of Alumnx-AI-Labs-Overview.pdf"
python -m scripts.check_mcp "Python"
uvicorn app.main:app --reload
```

The Knowledge Base PDF is not in this repository. Put it in the project folder first.

**3. Frontend**, in a second terminal

```bash
cd frontend
npm install
copy .env.example .env            # then fill in the values
npm run dev
```

Open http://localhost:5173 and create an account. An email listed in `ADMIN_EMAILS` also sees the dashboard.

## Tests and evaluation

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest                  # local Postgres, fake Gemini and jobs portal. No keys needed.
python -m scripts.evaluate        # 25 real cases. Uses Gemini credit.
```

The evaluation covers tool choice, answers, refusals, follow-up questions, resume reading, job ranking and links. It also compares vector-only with hybrid search and prints the similarity values used to set `MIN_SIMILARITY`.

Results on 30 December 2026:

- **First run: 19/25.** Three failures were real: the agent answered without searching the Knowledge Base. The tool description was made clearer. The other three were checks that were too strict, and were corrected.
- **Second run: 24/25.** The remaining failure was a check that expected "10 PM" in one exact format. It was corrected afterwards.
- **Search:** vector-only and hybrid search both found the right section for 11 of 11 questions, so this small set shows no difference. Hybrid was kept for exact names and fees.
- **Similarity:** real questions scored 0.70 or more and unrelated ones 0.58 or less, so `MIN_SIMILARITY` is 0.60.
- **Cost:** about Rs 0.08 for a Knowledge Base question (two Gemini calls and one embedding).

## Deploy

1. **Render:** New > Blueprint, choose this repository, and fill in the environment variables. `render.yaml` has the rest.
2. **Vercel:** import the repository, set the root directory to `frontend`, and add the variables from `frontend/.env.example`. `VITE_API_URL` is the Render URL.
3. Set `FRONTEND_ORIGINS` on Render to the Vercel URL, and add the same URL in Supabase under Authentication > URL Configuration.

Render's free plan sleeps when idle, so the first request can take about a minute.

## Limits of this version

- Scanned resumes are not supported, because there is no OCR.
- Skills are matched by name, with a list of common aliases. A rare skill that a job mentions only in its description may be missed.
- Usage limits count the last 24 hours, not the calendar day.
