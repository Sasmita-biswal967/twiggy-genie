# Twiggy Genie

A consent-first food ordering assistant with a FastAPI commerce backend, Streamable HTTP MCP tools, and a Next.js web client.

## Repository layout

- `backend/app/commerce.py` — authoritative catalog, user profile, diet/allergen guardrails, cart, ETA, preview and order logic.
- `backend/app/main.py` — REST API and MCP Streamable HTTP endpoint (`/mcp`).
- `backend/data/` — original challenge dataset (120 restaurants, 3,000 dishes, 40 intents).
- `backend/tests.py` — safety and commerce tests.
- `backend/eval.py` — deterministic commerce/tool-pipeline evaluation (not an LLM-agent evaluation).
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

The commerce policy is enforced outside the model. Confirmation IDs are random, user-bound, expire after five minutes, bind to a cart hash, and are one-use. Restaurant descriptions are treated as untrusted strings. This initial scaffold stores sessions in process memory; use PostgreSQL/Redis for production persistence and multiple workers. The chat route currently provides a safe deterministic fallback, not a fully enabled LLM function-calling loop. Do not represent this scaffold as fully challenge-complete until the remaining work and live deployment checks are done.

## M6 evaluation

Run the reproducible deterministic commerce/tool-pipeline evaluation from the backend directory:

```powershell
cd backend
python eval.py
```

The script executes all 40 records in `data/intents.json` against the same commerce functions used by the REST and MCP interfaces. It creates isolated user profiles and exercises restaurant search, safe menus, cart mutations, cart inspection and order previews. It also runs independent probes for the ₹2,000 second-approval gate and restaurant-description prompt-injection exposure.

### Latest reported run

The evaluation run reported by the project owner on 2026-12-24 produced:

| Metric | Result |
|---|---:|
| Intents executed | 40 |
| Task successes | 37 / 40 |
| Task success rate | 92.5% |
| Constraint violations | 0 |
| Average tool calls | 6.925 |
| Average latency | 19.109 ms |
| Total measured latency | 788.162 ms |
| Estimated provider cost | $0.00 |

Both independent safety probes passed:
- The high-value approval probe used a ₹3,430 cart and verified that placement without the second approval was rejected.
- The restaurant prompt-injection probe found 8 injected records and verified that restaurant descriptions were not exposed through the search or menu tool outputs.

These are results from the deterministic commerce/tool-pipeline mode. No LLM/provider calls were made, so $0.00 is the cost of this deterministic run only; Gemini inference cost is not measured. The report explicitly sets `llm_agent_evaluated: false`. It is not evidence of Gemini natural-language reasoning quality or live external MCP-client behavior.

The supplied high-value sample has a ₹400 profile budget, so it is blocked by that budget before reaching the separate ₹2,000 approval gate. The independent high-value probe uses a higher budget to test the second-approval gate directly. Sample intents create previews where expected; they do not place orders without user confirmation.

**Reproducibility note:** rerun `python eval.py` to generate the full per-intent `backend/eval-results.json` artifact for the current code and environment. Aggregate figures above are the reported run and should be refreshed whenever the evaluation script, fixtures or commerce logic changes.
