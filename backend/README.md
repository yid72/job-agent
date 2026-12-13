# Job Agent Backend

Searches job boards across 30 target companies, filters by location (Bay Area / Seattle / Remote), and ranks results against your resume using embeddings + Claude reranking.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Create `.env`:
```
ANTHROPIC_API_KEY=your_key_here
```

## Start the server

```bash
uvicorn app.main:app --reload
```

API docs available at `http://localhost:8000/docs`

On startup, if no companies are saved yet, the curated list in `app/data/target_companies.json` is loaded automatically.

---

## Quick start

```bash
# 1. Seed the company list (30 companies across 3 categories)
curl -X POST "http://localhost:8000/companies/load-defaults"

# 2. Run a full search (fetches all companies, filters, ranks)
curl "http://localhost:8000/search?top_k=20"

# 3. Browse results
curl "http://localhost:8000/search/results"

# 4. Mark a job as applied
curl -X PATCH "http://localhost:8000/jobs/<id>/status" \
  -H "Content-Type: application/json" \
  -d '{"status": "applied"}'
```

---

## Agent mode

`POST /agent/chat` runs a tool-using agent (Claude Opus 5.5). Instead of the fixed `/search` pipeline,
Claude decides which tools to call: list/search companies, read full postings, save jobs with a reason,
update statuses, read the resume, remember preferences, and (optionally) search the web.
Code lives in `app/agent/` (`tools.py` = tools, `runner.py` = loop + sessions).

```bash
# Streams Server-Sent Events: session, text, tool_call, tool_result, error, done
curl -N -X POST http://localhost:8000/agent/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Find staff-level AI infra roles at AI companies in the Bay Area and save the best 3"}'

# Continue the conversation with the session_id from the `done` event
curl -N -X POST http://localhost:8000/agent/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Any of those remote-friendly?", "session_id": "<id>"}'
```

Preferences: every `*.md` in `memory/` (except `MEMORY.md`) is loaded into the agent's system prompt;
`remember_preference` appends to `memory/agent_notes.md`. Sessions are in memory and reset on restart.

Settings (`.env`): `AGENT_MODEL` (default `claude-opus-5-5`), `AGENT_EFFORT` (`medium`),
`AGENT_MAX_ITERATIONS` (`25`), `AGENT_WEB_TOOLS` (`true`; turn off if web search isn't enabled for your org).

---

## API Reference

### Companies

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/companies` | List all saved companies |
| `GET` | `/companies?category=ai` | List companies by category (`ai` / `fintech` / `other`) |
| `POST` | `/companies` | Add a company `{"name": "...", "job_site_url": "..."}` |
| `POST` | `/companies/load-defaults` | Seed all 30 curated companies |
| `POST` | `/companies/load-defaults?category=ai` | Seed only one category |
| `POST` | `/companies/load-defaults?overwrite=true` | Re-seed and overwrite existing |
| `DELETE` | `/companies/{name}` | Remove a company |

### Search

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/search` | Search all saved companies |
| `GET` | `/search?company=Anthropic` | Search one company by name |
| `GET` | `/search?category=ai` | Search one category |
| `GET` | `/search?top_k=10` | Return top N results (default 20, max 100) |
| `GET` | `/search?rerank=false` | Skip LLM reranking (faster, cheaper) |

### Results & tracking

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/search/results` | All stored jobs, sorted by score |
| `GET` | `/search/results?status=new` | Filter by status |
| `GET` | `/search/results?company=Anthropic` | Filter by company |
| `GET` | `/search/stats` | Counts by status |
| `PATCH` | `/jobs/{id}/status` | Update status: `new` / `seen` / `applied` / `dismissed` |

### Single-company match (original)

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/match?company=Anthropic` | Match resume against one saved company |
| `GET` | `/match?job_site_url=https://...` | Match resume against any job board URL |

### Utilities

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/usage` | Claude API token usage and cost |
| `GET` | `/health` | Health check |

---

## Company list

**AI (12):** Anthropic, OpenAI, Scale AI, Cohere, Weights & Biases, Databricks, Anyscale, Groq, Perplexity AI, Together AI, ElevenLabs, Allen Institute for AI

**Fintech (7):** Stripe, Coinbase, Robinhood, Remitly, Upstart, Ripple, SoFi

**Other (11):** Apple, Meta, Google, NVIDIA, Netflix, Coupang, Rippling, Snowflake, Instacart, Figma, DoorDash

> Apple, Meta, and Google use custom JS-rendered job boards — scraping results will be limited. All others use Greenhouse or Lever APIs.

---

## How matching works

1. **Scrape** — Fetch all job postings from each company's Greenhouse or Lever board in parallel
2. **Filter** — Drop jobs outside Bay Area / Seattle / Remote and non-engineering roles (sales, marketing, HR, intern, director+)
3. **Embed** — Rank all remaining jobs against your resume using `all-MiniLM-L6-v2` cosine similarity
4. **Rerank** — Top candidates are re-scored by Claude (Haiku) for semantic fit, with a one-sentence reason per job
5. **Persist** — Results saved to `jobs.db` (SQLite); re-running updates scores but preserves your `applied`/`dismissed` statuses

## Resume

Place your resume in `resumes/`. Supported formats: `.pdf`, `.docx`, `.txt`. The most recently modified file is used automatically.
