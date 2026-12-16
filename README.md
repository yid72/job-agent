# Job Agent

Searches job boards at a list of target companies, filters by location (Bay Area / Seattle / Remote), and ranks results against your resume using embeddings plus Claude reranking.

It also has an **agent mode** (the Agent page in the UI, `POST /agent/chat` in the backend): you ask in plain language, and Claude decides which companies to search, reads the full postings, and saves the jobs it recommends along with its reasons. Both modes share the same job list. Agent turns are billed to your Anthropic API credits, which are separate from a Claude Pro/Max subscription.

| Folder               | What it is                                    | Details               |
| -------------------- | --------------------------------------------- | --------------------- |
| [`backend/`](backend) | FastAPI server, SQLite storage (`jobs.db`)    | `backend/README.md`   |
| [`ui/`](ui)           | React + TypeScript + Vite frontend            | `ui/README.md`        |

## Screenshots

**Matched jobs**: ranked results with salary and return-to-office (RTO) policy, plus a status you set for each job.

![Matched jobs](docs/screenshots/matched-jobs.png)

**Agent**: ask in plain language; Claude searches, reads postings and saves the jobs it recommends.

![Agent](docs/screenshots/agent.png)

**Companies**: target companies and where their job postings come from; filter by name or category, and add, edit or delete companies.

![Companies](docs/screenshots/companies.png)

## Prerequisites

- Python 3 (for the backend)
- Node.js 20.19+ or 22.12+ (for the UI)
- An Anthropic API key

## First-time setup

```bash
# Backend
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
echo "ANTHROPIC_API_KEY=your_key_here" > .env
# Put your resume (.pdf, .docx or .txt) in backend/resumes/

# UI
cd ../ui
npm install
```

## Run

Use two terminals.

**Terminal 1: backend** (http://localhost:8000, API docs at http://localhost:8000/docs)

```bash
cd backend
source .venv/bin/activate
uvicorn app.main:app --reload
```

**Terminal 2: UI** (http://localhost:5173)

```bash
cd ui
npm run dev
```

Open http://localhost:5173. The UI calls `/api/*`, which the Vite dev server forwards to the backend at `http://localhost:8000`. If the backend runs elsewhere, start the UI with `BACKEND_URL=http://host:port npm run dev`.
