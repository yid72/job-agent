# Job Agent UI

React + TypeScript + Vite frontend for the job-agent FastAPI backend (`../backend`).

## Prerequisites

- Node.js 20.19+ or 22.12+ (required by Vite 8)
- The backend running (see `../backend/README.md`), by default at `http://localhost:8000`

## Run in development

```bash
# 1. Start the backend (in another terminal)
cd ../backend
source .venv/bin/activate
uvicorn app.main:app --reload

# 2. Install dependencies and start the UI
cd ../ui
npm install
npm run dev
```

Open http://localhost:5173.

The Vite dev server forwards every `/api/*` request to the backend (stripping the `/api` prefix), so no CORS setup is needed. To point at a backend on a different host or port, set `BACKEND_URL`:

```bash
BACKEND_URL=http://localhost:9000 npm run dev
```

## Other scripts

| Command           | What it does                                        |
| ----------------- | --------------------------------------------------- |
| `npm run build`   | Type-check and build a production bundle to `dist/` |
| `npm run preview` | Serve the built `dist/` locally                     |
| `npm run lint`    | Lint the code with Oxlint                           |

Note: the `/api` proxy in `vite.config.ts` applies to `npm run dev` and `npm run preview`. If you serve `dist/` from any other host, that host needs its own proxy from `/api` to the backend.
