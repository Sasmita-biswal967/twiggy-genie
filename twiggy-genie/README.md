# Twiggy Genie

A consent-first food ordering assistant with a FastAPI commerce backend, Streamable HTTP MCP tools, and a Next.js web client.

## Repository layout

- `backend/app/commerce.py` — authoritative catalog, user profile, diet/allergen guardrails, cart, ETA, preview and order logic.
- `backend/app/main.py` — REST API and MCP Streamable HTTP endpoint (`/mcp`).
- `backend/data/` — original challenge dataset (120 restaurants, 3,000 dishes, 40 intents).
- `backend/tests.py` — safety and commerce tests.
- `backend/eval.py` — baseline intent policy-path report (not yet live-agent evaluation).
- `frontend/` — Next.js chat and cart interface.

## Run locally

Terminal 1:

```powershell
cd backend
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Terminal 2:

```powershell
cd frontend
npm install
copy .env.example .env.local
npm run dev
```

Open `http://localhost:3000`. Backend health: `http://localhost:8000/health`.

## Deploy architecture

- Frontend: Vercel, root directory `frontend`, env `NEXT_PUBLIC_API_URL=https://<backend-host>`.
- Backend + MCP: Render web service, root directory `backend`, Docker runtime, health check `/health`.
- Configure `CORS_ORIGINS` to the exact Vercel origin. Add a managed PostgreSQL database and migrate in-memory stores before scaling beyond a single backend process.

## Security notes / known work remaining

The commerce policy is enforced outside the model. Confirmation IDs are random, user-bound, expire after five minutes, bind to a cart hash, and are one-use. Restaurant descriptions are treated as untrusted strings. This initial scaffold stores sessions in process memory; use PostgreSQL/Redis for production persistence and multiple workers. The chat route currently provides a safe deterministic fallback, not a fully enabled LLM function-calling loop. The evaluation script is a baseline report, not a completed end-to-end M6 pass. Do not represent this scaffold as fully challenge-complete until the remaining work and live deployment checks are done.
