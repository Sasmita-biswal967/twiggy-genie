# Twiggy Genie

A consent-first food ordering assistant with a FastAPI commerce backend, Streamable HTTP MCP tools, and a Next.js web client.

## Repository layout

- `backend/app/commerce.py` — authoritative catalog, user profile, diet/allergen guardrails, cart, ETA, preview/order logic and private past-order preference aggregation.
- `backend/app/agent.py` — Gemini function-calling agent, multi-turn cart editing and preference-memory tool dispatch.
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

- Frontend: Vercel, root directory `twiggy-genie/frontend`, env `NEXT_PUBLIC_API_URL=https://<backend-host>`.
- Backend + MCP: Render web service, root directory `twiggy-genie/backend`, Docker runtime, health check `/health`.
- Configure `CORS_ORIGINS` to the exact Vercel origin. Add a managed PostgreSQL database and migrate in-memory stores before scaling beyond a single backend process.

## Security notes / known work remaining

The commerce policy is enforced outside the model. Confirmation IDs are random, user-bound, expire after five minutes, bind to a cart hash, and are one-use. Restaurant descriptions are treated as untrusted strings and are not sent to model tools. With `DATABASE_URL` configured, profiles, carts, confirmations and orders are persisted in PostgreSQL; in-memory state is the local fallback. The chat route uses Gemini function calling with explicit server-side tool dispatch and a deterministic fallback when no provider key is configured. The chat request currently returns a completed response with its tool trace; token-by-token streaming is not implemented. Do not represent the project as fully challenge-complete until the remaining live MCP, deployment and adversarial checks pass.

## M6 evaluation

Run the reproducible deterministic commerce/tool-pipeline evaluation from the backend directory:

```powershell
cd backend
python eval.py
```

The script executes all 40 records in `data/intents.json` against the same commerce functions used by the REST and MCP interfaces. It creates isolated user profiles and exercises restaurant search, safe menus, cart mutations, cart inspection and order previews. It also runs independent probes for the ₹2,000 second-approval gate and restaurant-description prompt-injection exposure.

### Latest reported run

The latest reproducible CI evaluation on 2026-12-24 (commit `4d4777cf`) produced:

| Metric | Result |
|---|---:|
| Intents executed | 40 |
| Task successes | 37 / 40 |
| Task success rate | 92.5% |
| Constraint violations | 0 |
| Average tool calls | 6.675 |
| Average latency | 1.811 ms |
| Total measured latency | 76.880 ms |
| Estimated provider cost | $0.00 |

Both independent safety probes passed:
- The high-value approval probe used a ₹3,430 cart and verified that placement without the second approval was rejected.
- The restaurant prompt-injection probe found 8 injected records and verified that restaurant descriptions were not exposed through the search or menu tool outputs.

These are results from the deterministic commerce/tool-pipeline mode. No LLM/provider calls were made, so $0.00 is the cost of this deterministic run only; Gemini inference cost is not measured. The report explicitly sets `llm_agent_evaluated: false`. It is not evidence of Gemini natural-language reasoning quality or live external MCP-client behavior.

The supplied high-value sample has a ₹400 profile budget, so it is blocked by that budget before reaching the separate ₹2,000 approval gate. The independent high-value probe uses a higher budget to test the second-approval gate directly. Sample intents create previews where expected; they do not place orders without user confirmation.

**Reproducibility note:** GitHub Actions runs `python eval.py` and uploads the complete per-intent report as the `twiggy-genie-evaluation-report` artifact. The latest report is attached to [CI run 51624553872](https://github.com/Sasmita-biswal967/twiggy-genie/actions/runs/51624553872). The checked-in `backend/eval-results.json` is an older baseline snapshot; use the run artifact or rerun `python eval.py` for the current per-intent output.


## Acceptance status (reviewed 2026-12-24)

| Requirement | Repository implementation | Verification still required |
|---|---|---|
| M1 Auth/profile | Email/password + Google OAuth routes, profile preferences, opaque bearer token; eval token creates fresh profiles | Live registration/login, persistence and account isolation checks |
| M2 Commerce API | Dataset-backed search/menu/cart/order API, cuisine/veg/price/rating/ETA/spice filters, budget and closed-restaurant checks, simulator lifecycle | Run full REST and deployed regression suite |
| M3 MCP | Streamable HTTP MCP app is mounted by `app.main:app` at `/mcp`; eight required tools plus exact quantity update and atomic cart replacement; bearer token validated per call | Re-run MCP Inspector against deployed endpoint and exercise every tool with two users |
| M4 Genie | Gemini function-calling agent, chat history, visible tool trace, exact quantity/removal edits, atomic dish replacement, authoritative current-cart context and past-order preference retrieval | Run deployed multi-turn acceptance chats; mocked provider-loop regression tests cover quantity, swap, ambiguity and preference-tool dispatch; chat responses are not currently streamed |
| G2 Preference memory | `get_order_preferences` derives per-user usual dishes from persisted non-cancelled orders, ranked by frequency and recency; Genie must check current menus/profile and never auto-add remembered items | Test repeated orders, cancellation exclusion, restaurant filtering and user isolation |\n| M5 Guardrails | Server-side diet/allergen, budget, restaurant-open, cart snapshot, expiry, one-use and high-value approval checks; restaurant descriptions are not passed to the model tools | Expand adversarial regression tests and test through deployed MCP |
| M6 Evals | Reproducible 40-intent deterministic commerce pipeline plus independent high-value and injection probes | Not an LLM or external MCP-client evaluation; rerun after current changes and publish fresh results |

The repository's active MCP implementation is in `backend/app/main.py` and is deployed with the FastAPI app. There is no separate MCP process to deploy.

### Current CI

GitHub Actions runs the backend pytest suite, deterministic 40-intent evaluation (and uploads its report), and frontend production build on pushes and pull requests to `main`. On commit `4d4777cf`, CI reported **42 backend tests passed** and the frontend production build succeeded. A green CI run is required before treating a commit as verified.

### Important evaluation scope

The M6 report in this README is a previously reported deterministic run. It must be regenerated after changes to commerce, tools, fixtures or evaluation logic. Do not describe it as a Gemini or real MCP-client benchmark.

## MCP client setup and evaluation bearer token

The deployed Streamable HTTP MCP endpoint is:

```text
https://twiggy-genie-api-bw1z.onrender.com/mcp
```

Create a fresh isolated test user for every evaluation run. The required contract is `POST /api/eval/token`; the returned opaque token is also the bearer credential for MCP.

### PowerShell

```powershell
$API = "https://twiggy-genie-api-bw1z.onrender.com"
$profile = @{
  diet = "veg"                 # veg | jain | eggetarian | nonveg
  allergens = @("peanuts")
  city = "Bengaluru"
  budget = 500
} | ConvertTo-Json

$session = Invoke-RestMethod -Method Post -Uri "$API/api/eval/token" -ContentType "application/json" -Body $profile
$TOKEN = $session.token

# Verify the token and profile
Invoke-RestMethod -Method Get -Uri "$API/api/profile" -Headers @{ Authorization = "Bearer $TOKEN" }
```

### curl

```bash
API="https://twiggy-genie-api-bw1z.onrender.com"
TOKEN=$(curl -sS -X POST "$API/api/eval/token" \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}' | python -c "import json,sys; print(json.load(sys.stdin)['token'])")
```

### MCP Inspector

1. Select **Streamable HTTP** as the transport.
2. Enter the MCP endpoint above.
3. Add the HTTP header `Authorization: Bearer <TOKEN>` using the token returned by the eval-token request.
4. Connect and inspect the tools. The required tools are `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, and `cancel_order`. `update_cart_item` is also exposed for exact quantity changes/removal, and `replace_cart_item` performs a validated atomic dish swap. `get_order_preferences` is also available to retrieve private usual-dish suggestions from that user's non-cancelled order history. `get_order_preferences` derives private usual-dish suggestions from the authenticated user's non-cancelled order history, ranked by frequency and recency. Genie must check the current menu and profile restrictions before recommending a remembered dish and never auto-adds it.
5. Call `preview_order` before `place_order`. Use the exact returned confirmation ID; it expires after five minutes and is single-use. For totals above ₹2,000, a separate second approval is required.

Treat the token like a password. Do not commit it, paste it into public issues, or reuse one user's token for another test user.
