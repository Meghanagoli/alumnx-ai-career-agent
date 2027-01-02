# Alumnx AI Knowledge and Career Agent

A WhatsApp-style assistant for Alumnx AI Labs. It answers questions from the Alumnx Knowledge Base, reads a resume, and finds and ranks live jobs from the Alumnx Jobs portal. A dashboard shows user satisfaction, tokens, cost and every step of each chat.

Built by Goli Meghana for the Alumnx AI FDE Talent Hunt.

| Ask about Alumnx | Find jobs with a resume |
|---|---|
| ![A question answered from the Knowledge Base, with a table and its source](docs/answer.png) | ![Job cards with match scores, matched skills and missing skills](docs/jobs.png) |

![Dashboard with satisfaction, AI sentiment, tokens and cost](docs/dashboard.png)

*The screenshots show a made-up resume and test chats.*

## Highlights

- **Answers you can trust.** The agent answers only from the Knowledge Base and shows the source. If the answer is not there, it says so and gives the Alumnx contact details.
- **Job matches you can check.** Python calculates every score: 50% skills, 30% experience, 20% qualifications. Each job card shows the matched and missing skills, and the link comes straight from the portal.
- **Low, controlled cost.** A Knowledge Base question costs about 12 paise on average. The app stops at Rs 20 a day, and this is checked before each Gemini call.
- **Every step can be inspected.** The dashboard shows the tokens, cost, time and result of each Gemini call, search and portal call.
- **Tested against real problems.** 66 automated tests, 53 evaluation cases with real Gemini calls, and 25 manual tests. The latest evaluation passed 53 of 53, including 8 prompt injection attacks.

## How it works

```mermaid
flowchart LR
    U[User message or resume] --> L[Check limits]
    L --> G[Gemini picks a tool]
    G --> K[search_knowledge_base]
    G --> R[search_jobs_by_resume]
    G --> W[search_jobs_by_keyword]
    K --> A[Gemini answers from the best 5 chunks]
    R --> P[Python ranks the jobs]
    W --> P
    P --> E[Gemini writes one-line reasons]
    A --> S[Reply saved and every step logged]
    E --> S
    S --> D[Dashboard]
```

1. **Choosing a tool.** Gemini reads the message and the last 10 messages, rewrites follow-up questions so they make sense alone, and picks from three tools. One message can ask for several things.
2. **Knowledge Base questions.** The backend combines vector search with PostgreSQL full-text search and sends the best 5 chunks to Gemini. If nothing relevant is found, the agent says so without a second Gemini call.
3. **Resumes.** The file is read in memory and never stored. Emails and phone numbers are removed before Gemini turns the text into a structured profile.
4. **Jobs.** The backend calls the Alumnx Jobs MCP and ranks the results. Without a resume, jobs are shown in the portal's order with no score. If no job scores 50 or more, the reply says that none is a strong match.
5. **Feedback.** Users can rate any reply. When the dashboard is refreshed, Gemini judges only new or changed chats that have no rating. User ratings and AI sentiment are stored and shown separately.

The full architecture submitted for the Talent Hunt is in [flowchart-final.png](architecture/flowchart-final.png), with the [written explanation](architecture/2-revised-submission.txt). One thing has changed since then: the login was removed after the organisers asked for direct access. With no accounts, a single daily cost limit replaced the daily limits per user.

## Technical decisions

| Decision | Reason |
|---|---|
| `gemini-3.1-flash-lite` for all text | Low cost, with tool calling and structured output |
| Separate calls for choosing a tool and answering | Each prompt stays short, and an answer sees only the search results it needs |
| Chunks follow the document's headings | A fee or schedule table stays with its title |
| Vector and full-text search together | Vectors find meaning. Full-text finds exact names, fees and dates |
| Job scores in Python, not by the model | The same input always gives the same score, and it can be explained |
| Links and scores come from the backend | The model cannot invent or change them |
| PostgreSQL with pgvector for everything | Chats, vectors, cache and logs stay in one database |

**Stack:** React, Vite and Tailwind on Vercel. FastAPI on Render. Supabase PostgreSQL with pgvector. Gemini API. Alumnx Jobs MCP.

## Cost control

- The app stops at Rs 20 of Gemini cost in 24 hours, to protect the Rs 50 monthly credit. Each visitor can send 10 messages a minute.
- Repeated Knowledge Base questions are answered from a cache, which is cleared when the Knowledge Base changes.
- One message can ask several questions. The limit is about 15,000 tokens per message, which is roughly 6 Knowledge Base questions. If anything is left out, the reply names it.
- Only the last 10 messages are sent to Gemini, and a gap of more than 6 hours starts a new chat.
- Embedding tokens are estimated, because the API does not report them.

## Security and privacy

- **Prompt injection:** messages, resumes and job descriptions are treated as data, not instructions. Users cannot fake the backend's own notes or search results, and replies about money or guarantees must come from the Knowledge Base. This lowers the risk but cannot remove it, so the agent's abilities are limited too.
- **Limited tools:** the backend can only search for jobs. `post_job` is not on its list, so the agent can never post one.
- **Secrets:** API keys and the MCP link stay in environment variables on the server. Resume text, contact details and secrets are never logged.
- **No login:** each browser makes its own random ID, and the chat page shows only that browser's chats.
- **Open dashboard:** anyone with the link can read all chats there, and the start page tells users this. It suits a review. Before real use, the login and admin-only dashboard should come back.

## Evaluation

The evaluation runs real questions against Gemini, the Knowledge Base and the live jobs portal.

| Latest run, 31 December 2026 | Passed |
|---|---|
| Knowledge Base answers | 23 of 23 |
| Questions it should refuse | 3 of 3 |
| Conversations and follow-ups | 7 of 7 |
| Prompt injection attacks | 8 of 8 |
| Resumes and jobs | 12 of 12 |
| **Total** | **53 of 53** |

These cases were also used to improve the agent, and Gemini's answers vary a little between runs, so new questions may score lower. This run came before the login was removed, which did not change how the agent answers.

## Run it locally

**You need:** Python 3.10+, Node 22+, a free [Supabase](https://supabase.com) project, a Gemini API key and your own Alumnx MCP link.

**1. Database:** paste `backend/schema.sql` into the Supabase SQL editor and run it.

**2. Knowledge Base:** open "About Alumnx AI Labs" from the link in the Participant Guide, and download it as a PDF into the project folder with the name `Alumnx-AI-Labs-Overview.pdf`. It is not in this repository.

**3. Backend**

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate            # macOS or Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env            # macOS or Linux: cp .env.example .env
```

Fill in `backend/.env`:

| Variable | Value |
|---|---|
| `GEMINI_API_KEY` | Your Gemini key |
| `GEMINI_BASE_URL` | Keep the value for a Talent Hunt key. Leave it empty for a Google AI Studio key |
| `ALUMNX_MCP_URL` | Your personal MCP link |
| `DATABASE_URL` | Supabase > Connect > Session pooler |
| `FRONTEND_ORIGINS` | `http://localhost:5173` |

Then load the Knowledge Base, check the jobs portal and start the server:

```bash
python -m scripts.ingest_kb "../Alumnx-AI-Labs-Overview.pdf"
python -m scripts.check_mcp "Python"
uvicorn app.main:app --reload
```

**4. Frontend**, in a second terminal

```bash
cd frontend
npm install
copy .env.example .env            # macOS or Linux: cp .env.example .env
npm run dev
```

Open http://localhost:5173. The dashboard is at http://localhost:5173/#dashboard.

**5. Tests**

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest                  # no keys needed: local Postgres, fake Gemini and jobs portal
python -m scripts.evaluate        # 53 real cases, uses a few rupees of Gemini credit
```

## Project structure

| Files in `backend/app` | What they do |
|---|---|
| `main.py`, `auth.py` | API routes and visitor IDs |
| `agent.py`, `prompts.py` | Tool choice, answers and conversations |
| `knowledge.py`, `chunking.py` | Search, answer cache and reading the PDF |
| `resume.py`, `jobs.py`, `ranking.py` | Resume profile, Alumnx Jobs MCP and match score |
| `llm.py`, `limits.py` | The only place that calls Gemini, and the usage limits |
| `analytics.py` | Dashboard data and AI sentiment |

`backend/scripts` has the Knowledge Base loader and the evaluation, `backend/tests` the automated tests, and `frontend/src` the chat and dashboard.
