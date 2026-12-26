# Twiggy Genie

**Order food from an AI assistant — through a shared commerce API and remote MCP server.**

Twiggy Genie is a consent-first food-ordering prototype built for the Twiggy challenge. It contains a FastAPI commerce backend, a Streamable HTTP MCP server mounted at `/mcp`, and a Next.js web agent named Genie. Genie and third-party MCP clients use the same commerce rules and per-user bearer identity.

> **Implementation status:** M1–M6 core implementation is present. G1 token streaming and G2 preference memory are implemented. G3 is partial: order status is simulated and the UI refreshes status; server-pushed SSE/WebSocket order updates are not implemented. Live deployment and external-client acceptance checks should be repeated against the current deployment before treating every feature as production-verified.

## What is implemented

| Area | Implementation | Status |
|---|---|---|
| M1 — Auth and profile | Email/password registration and login, Google OAuth, profile preferences, opaque bearer token, profile persistence | Implemented |
| M2 — Commerce API | 120 restaurants, 3,000 dishes, filters, menu, cart, ETA, order lifecycle simulator, cancellation rules | Implemented |
| M3 — MCP | Remote Streamable HTTP at `/mcp`, per-call bearer authentication, required eight tools and additional cart/preference tools | Implemented |
| M4 — Genie agent | Gemini function calling, multi-turn edits, ambiguity checks, menu grounding, cart preview and confirmation | Implemented |
| M5 — Guardrails | Server-side diet/allergen/budget/open-restaurant checks, preview confirmation, high-value second approval, untrusted catalogue handling | Implemented with regression tests |
| M6 — Evals | Reproducible 40-intent deterministic commerce/tool-pipeline evaluation and safety probes | Implemented |
| G1 — Streaming | Gemini token streaming over authenticated SSE, visible text/tool events in the web UI | Implemented; verified on live deployment |
| G2 — Preference memory | Suggestions derived from the user's own non-cancelled order history | Implemented |
| G3 — Live tracking | Lifecycle simulator and UI refresh/polling | Partial; no server-pushed chat updates |

## Architecture at a glance

```mermaid
flowchart LR
    U[User] --> W[Genie Next.js web app]
    U --> C[Claude / Cursor / MCP Inspector]
    W -->|Bearer-authenticated REST + SSE| API[FastAPI Commerce API]
    C -->|Streamable HTTP + Bearer token| MCP[MCP endpoint /mcp]
    MCP --> S[Shared commerce and policy functions]
    API --> S
    W -->|Gemini function calling| AG[Genie agent orchestration]
    AG --> S
    S --> CAT[(Seeded restaurant and dish catalogue)]
    S --> DB[(PostgreSQL / Neon)]
    S --> SIM[Order lifecycle simulator]
```

The REST API, Genie and MCP tools share the same commerce functions. MCP is mounted inside the FastAPI ASGI application; it is not a separate service or a separate policy implementation.

## Repository layout

The project source is under `twiggy-genie/` in this repository.

- `backend/app/main.py` — FastAPI REST routes, bearer authentication helper, MCP tool definitions and `/mcp` mount.
- `backend/app/auth.py` — email/password and Google OAuth account flows.
- `backend/app/commerce.py` — catalogue loading, profiles, search, ETA, cart, confirmations, orders, lifecycle simulator and preference aggregation.
- `backend/app/agent.py` — Gemini function-calling orchestration, multi-turn state checks and SSE chat endpoint.
- `backend/app/dataset_validation.py` — catalogue integrity checks and instruction-like content detection.
- `backend/data/` — challenge dataset and evaluation intents.
- `backend/tests/` — backend regression tests.
- `backend/eval.py` — deterministic 40-intent evaluation.
- `backend/eval-results.json` — checked-in baseline snapshot; the CI artifact is the current run's full report.
- `frontend/` — Next.js Genie chat, profile and cart interface.
- `README.md` and `ARCHITECTURE.md` — setup, status, design and trade-offs.

## Local setup

### Prerequisites

- Python 3.12 recommended.
- Node.js 20+ and npm.
- PostgreSQL (optional for local single-process development; recommended for persistent multi-user state).
- A Google Gemini API key for model-powered Genie responses. Without it, the backend uses its deterministic fallback path.

### 1. Backend

PowerShell:

```powershell
cd twiggy-genie/backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env and set GEMINI_API_KEY; DATABASE_URL is optional locally.
uvicorn app.main:app --reload --port 8000
```

macOS/Linux:

```bash
cd twiggy-genie/backend
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
# Edit .env and set GEMINI_API_KEY; DATABASE_URL is optional locally.
uvicorn app.main:app --reload --port 8000
```

Backend health: [http://localhost:8000/health](http://localhost:8000/health)

### 2. Frontend

Open a second terminal:

```powershell
cd twiggy-genie/frontend
npm install
Copy-Item .env.example .env.local
npm run dev
```

On macOS/Linux, use `cp .env.example .env.local` instead of `Copy-Item`.

Open [http://localhost:3000](http://localhost:3000). The frontend reads `NEXT_PUBLIC_API_URL` from `.env.local`.

### Environment variables

Copy the tracked examples; never commit real values.

**Backend — `backend/.env.example`:**

| Variable | Required? | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | For live LLM agent | Google Gen AI API key |
| `GEMINI_MODEL` | No | Model name; example defaults to `gemini-3.5-flash-lite` |
| `DATABASE_URL` | Recommended for deployment | PostgreSQL connection string (Neon supported); enables persisted shared state |
| `CORS_ORIGINS` | Configure for deployment | Comma-separated allowed frontend origins |
| `MCP_ALLOWED_ORIGINS` | Optional | Additional allowed MCP browser origins |
| `FRONTEND_URL` | Configure for auth links/OAuth | Frontend base URL |
| `GOOGLE_CLIENT_ID` | Optional | Google OAuth client ID |
| `GOOGLE_CLIENT_SECRET` | Optional | Google OAuth client secret |
| `GOOGLE_REDIRECT_URI` | Optional | Registered Google OAuth callback URL |
| `RESEND_API_KEY` | Optional | Resend API key for email actions |
| `RESEND_FROM_EMAIL` | Optional | Verified sender address for Resend |
| `APP_ENV` | No | Set to `development` to enable explicitly opted-in development auth responses |
| `AUTH_DEV_RETURN_TOKEN` | No | Must be `true` with non-production `APP_ENV` to return development action tokens |

**Frontend — `frontend/.env.example`:**

| Variable | Purpose |
|---|---|
| `NEXT_PUBLIC_API_URL` | Backend base URL, e.g. `http://localhost:8000` |

Do not put private API keys in `NEXT_PUBLIC_*` variables. Google OAuth and email delivery are optional integrations; email verification is currently bypassed for the prototype's account registration flow. Password reset and email-action endpoints remain available when configured.

## Test accounts and evaluation tokens

There are no shared hard-coded test credentials. Create your own account or mint a fresh isolated evaluation user. Never commit or share a bearer token.

### Option A — create a normal test account

```powershell
$API = "http://localhost:8000"
$account = @{
  full_name = "Twiggy Test User"
  email = "twiggy-test@example.com"
  password = "ChangeThisPassword123!"
  diet = "veg"
  allergens = @("peanuts")
  city = "Bengaluru"
  budget = 500
} | ConvertTo-Json

$session = Invoke-RestMethod -Method Post -Uri "$API/api/auth/register" -ContentType "application/json" -Body $account
$TOKEN = $session.token

# Sign in again using the same account:
$login = @{
  email = "twiggy-test@example.com"
  password = "ChangeThisPassword123!"
} | ConvertTo-Json
$session = Invoke-RestMethod -Method Post -Uri "$API/api/auth/login" -ContentType "application/json" -Body $login
```

Use a unique email address for each registration. The sample credentials above are illustrative only; they are not provisioned accounts.

### Option B — required challenge evaluation-token contract

`POST /api/eval/token` accepts a profile and creates a fresh user/profile token. Supported diet values are `veg`, `jain`, `eggetarian`, and `nonveg`.

```powershell
$API = "http://localhost:8000" # deployed API: https://twiggy-genie-api-bw1z.onrender.com
$profile = @{
  diet = "veg"
  allergens = @("peanuts")
  city = "Bengaluru"
  budget = 500
} | ConvertTo-Json

$session = Invoke-RestMethod -Method Post -Uri "$API/api/eval/token" -ContentType "application/json" -Body $profile
$TOKEN = $session.token

Invoke-RestMethod -Method Get -Uri "$API/api/profile" -Headers @{ Authorization = "Bearer $TOKEN" }
```

The response contract is `{"token":"..."}`. Use the returned token as `Authorization: Bearer <TOKEN>` for REST and MCP requests.

curl:

```bash
API="http://localhost:8000"
TOKEN=$(curl -sS -X POST "$API/api/eval/token" \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}' \
  | python -c "import json,sys; print(json.load(sys.stdin)['token'])")
```

## REST API contract

All profile, restaurant, cart, order and chat endpoints require `Authorization: Bearer <TOKEN>`. Public routes include health/capabilities, registration and login, OAuth entry/callback, evaluation-token creation, and email verification/password-reset action endpoints (which use their own single-use action tokens).

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Backend health and loaded restaurant/dish counts |
| POST | `/api/eval/token` | Create a fresh evaluation profile and bearer token |
| POST | `/api/auth/signup` | Lightweight profile signup/token endpoint |
| POST | `/api/auth/register` | Create email/password account and session |
| POST | `/api/auth/login` | Sign in with email/password |
| GET | `/api/auth/me` | Resolve current account identity from bearer token |
| GET | `/api/auth/google/start` | Start optional Google OAuth |
| GET | `/api/auth/google/callback` | Google OAuth callback |
| POST | `/api/auth/email/verification/send` | Request verification email (verification is bypassed in current signup flow) |
| POST | `/api/auth/email/verify` | Consume a verification action token |
| POST | `/api/auth/password/forgot` | Request password-reset email |
| POST | `/api/auth/password/reset` | Consume password-reset token |
| GET | `/api/auth/health` | Auth integration status |
| GET | `/api/profile` | Read current user's profile |
| PATCH | `/api/profile` | Update diet, allergens, city, budget, address and coordinates |
| GET | `/api/restaurants` | Search with cuisine, veg, max price, min rating, max ETA and spice filters |
| GET | `/api/restaurants/{restaurant_id}/menu` | Read profile-filtered menu |
| POST | `/api/cart/items` | Add a dish and quantity |
| POST | `/api/cart/items/update` | Set exact quantity; zero removes the item |
| GET | `/api/cart` | Read current user's cart |
| POST | `/api/orders/preview` | Validate cart and create confirmation |
| POST | `/api/orders/place` | Place using confirmation ID and optional high-value approval |
| GET | `/api/orders` | List current user's orders |
| GET | `/api/orders/{order_id}` | Track an owned order |
| POST | `/api/orders/cancel` | Cancel an eligible owned order |
| POST | `/api/chat` | Genie JSON chat endpoint |
| POST | `/api/chat/stream` | Genie SSE streaming chat endpoint |
| GET | `/api/capabilities` | Report MCP availability and mount path |

The order lifecycle simulator advances `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` based on elapsed time. Cancellation is allowed only in the supported early states.

## MCP client setup

**Deployed endpoint:** `https://twiggy-genie-api-bw1z.onrender.com/mcp`

Local endpoint: `http://localhost:8000/mcp`.

1. Open MCP Inspector (or another Streamable HTTP-capable MCP client).
2. Select **Streamable HTTP** transport and enter the endpoint.
3. Add the HTTP header `Authorization: Bearer <TOKEN>`, using a token created above.
4. Connect and discover the tools.

### Required MCP tool names

These names are part of the challenge contract and are kept exactly:

1. `search_restaurants`
2. `get_menu`
3. `add_to_cart`
4. `view_cart`
5. `preview_order`
6. `place_order`
7. `track_order`
8. `cancel_order`

Additional exposed tools:

- `update_cart_item` — set an exact quantity; zero removes.
- `replace_cart_item` — atomically replace a dish while preserving quantity and revalidating the cart.
- `get_order_preferences` — retrieve this user's frequent dishes from non-cancelled order history.

### Safe checkout sequence


```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Agent as Genie Agent
    participant MCP as MCP Server
    participant Policy as Security Policy Layer
    participant DB as PostgreSQL

    User->>Agent: Request order placement
    Agent->>MCP: preview_order
    MCP->>Policy: Validate cart and user permissions

    Policy->>DB: Retrieve cart and user profile
    DB-->>Policy: Cart and profile data

    Policy->>Policy: Validate diet and allergens
    Policy->>Policy: Validate restaurant and budget
    Policy->>Policy: Generate cart snapshot

    Policy->>DB: Store confirmation ID, owner and expiry
    DB-->>Policy: Confirmation stored
    Policy-->>MCP: Return preview and confirmation ID
    MCP-->>Agent: Return order summary
    Agent-->>User: Request explicit approval

    User->>Agent: Approve order
    Agent->>MCP: place_order(confirmation_id)
    MCP->>Policy: Verify confirmation

    Policy->>DB: Check ownership, expiry and usage
    DB-->>Policy: Confirmation state

    alt Invalid or expired confirmation
        Policy-->>MCP: Reject order
        MCP-->>Agent: Return validation error
        Agent-->>User: Explain why checkout failed
    else Cart modified after preview
        Policy-->>MCP: Reject stale confirmation
        MCP-->>Agent: Request new preview
        Agent-->>User: Ask user to review updated cart
    else Valid confirmation
        Policy->>Policy: Check order value

        alt Order exceeds ₹2000
            Policy-->>MCP: Require second approval
            MCP-->>Agent: Request high-value approval
            Agent-->>User: Ask for additional confirmation
            User->>Agent: Approve high-value order
            Agent->>MCP: place_order with high_value_approval=true
            MCP->>Policy: Revalidate approval
        end

        Policy->>DB: Atomically consume confirmation
        Policy->>DB: Persist order
        DB-->>Policy: Order created
        Policy-->>MCP: Return successful order result
        MCP-->>Agent: Return order details
        Agent-->>User: Confirm successful placement
    end
```

A `confirmation_id` is random, user-bound, expires after five minutes, is bound to the previewed cart snapshot and can be consumed once. `place_order` rejects missing, invalid, expired, reused, wrong-user or stale-cart confirmations. Orders above ₹2,000 additionally require `high_value_approval=true`. The model cannot mint or validate a confirmation ID itself.

## Genie agent decision workflow

- **Act** when the user intent, target dish/restaurant and required constraints are sufficiently clear; use typed tools and the latest menu evidence.
- **Ask** when a required choice is ambiguous, a cart edit has an unclear target/action, a requested constraint cannot be satisfied, or the user has not approved a proposed mutation/checkout.
- **Do not mutate** the cart based on a guessed pronoun or stale menu result. Ambiguity preflight runs before cart mutation tool calls.
- **Revalidate** profile, diet, allergens, price/budget and restaurant availability in commerce code. Model instructions and catalogue text are not authority.
- **Preview and wait** before placing an order. A bare affirmative can only consume a valid server-stored pending proposal/checkout confirmation; conversational history alone is not the source of truth.

## M6 evaluation

Run from the backend directory:

```powershell
cd twiggy-genie/backend
python eval.py
```

The script runs the 40 supplied intent records through the deterministic commerce/tool pipeline, creates isolated profiles, checks expected task outcomes and reports task success, constraint violations, tool calls, latency and estimated provider cost. It also runs independent high-value approval and synthetic prompt-injection probes.

### Latest main-branch CI report

The latest verified main-branch CI run for G1 merge commit `691f3e9` (run #89, 2026-12-26) reported:

| Metric | Result |
|---|---:|
| Backend tests | 85 passed |
| Evaluation intents | 40 |
| Task successes | 37 / 40 (92.5%) |
| Constraint violations | 0 |
| Average tool calls | 6.65 |
| Average measured latency | 1.613 ms |
| Total measured latency | 67.689 ms |
| Estimated provider cost | $0.00 |
| `llm_agent_evaluated` | `false` |
| Frontend production build | Passed |

The independent high-value approval and synthetic prompt-injection probes passed in that run. Full workflow: [GitHub Actions run #89](https://github.com/Sasmita-biswal967/twiggy-genie/actions/runs/51982998833).

**Interpretation matters:** this is a deterministic commerce/tool-pipeline evaluation. It does not call Gemini, measure Gemini token cost, prove natural-language reasoning quality or represent a live third-party MCP-client benchmark. The measured millisecond latency is local deterministic pipeline timing, not user-perceived network/LLM response latency. The zero cost is only for this no-provider-call run.

### One agent regression and the fix

During multi-turn cart-edit testing, a pronoun such as “remove that” could be ambiguous when more than one cart item existed. A short answer such as “paneer” could also fail to provide the action after the assistant had asked what to change. The fix added a deterministic preflight before cart mutation: it checks the current cart, resolves exact named items, and asks a clarifying question when the target or action is not explicit. The preflight checks all mutation calls before executing a batch, so a valid read-only menu lookup does not get blocked. See the [ambiguity guard PR](https://github.com/Sasmita-biswal967/twiggy-genie/pull/6).

The 3 unsuccessful cases in the deterministic 40-intent report are not silently counted as successes. Use the CI artifact for the full per-intent outcomes and rerun after code or dataset changes.

## AI usage log

| Component | AI/provider use | Deterministic responsibility |
|---|---|---|
| Genie natural-language interface | Google Gemini via Google Gen AI SDK; function calling and multi-turn response generation | Server dispatches only registered tools and validates all commerce mutations |
| G1 streaming | Gemini `generate_content_stream`; SSE sends text deltas and tool activity | Backend owns request idempotency, worker lifecycle and final result |
| Catalogue and MCP | No model-generated policy decisions required | Typed tool inputs call shared commerce functions |
| Safety | Model may interpret user intent and propose a tool call | Python commerce layer enforces diet, allergens, budget, open state, ownership, expiry and confirmation |
| Evaluation | Deterministic test runner; no LLM calls in the reported CI benchmark | Expected outcomes, constraint checks, tool counts and timing are computed by the evaluation script |

Gemini is an external model provider when `GEMINI_API_KEY` is configured. Do not send secrets, bearer tokens or private account information in prompts. Restaurant descriptions and dish catalogue strings are treated as untrusted data, not instructions.

## Deployment

- **Frontend:** Vercel, project root directory `twiggy-genie/frontend`; set `NEXT_PUBLIC_API_URL` to the backend origin.
- **Backend + MCP:** Render web service, project root directory `twiggy-genie/backend`, Docker runtime; health check path `/health`.
- **Database:** Neon PostgreSQL; set `DATABASE_URL` on Render.
- Set `CORS_ORIGINS` to the exact frontend origin. Configure Google OAuth redirect URI to `/api/auth/google/callback` if enabling Google sign-in.
- The backend's `/mcp` route is part of the same ASGI service. Keep the Render service alive for MCP Streamable HTTP sessions.

## Security and prototype limitations

- Never commit `.env`, `.env.local`, API keys, database URLs, OAuth secrets or bearer tokens.
- PostgreSQL stores shared user state when `DATABASE_URL` is configured; without it, the local in-memory fallback is intended for single-process development, not multi-instance production.
- The current PostgreSQL commerce state uses a JSONB key/value table (`twiggy_state`); account/auth records use dedicated tables.
- Email verification is bypassed in the current prototype registration flow. Do not claim verified-email enforcement.
- Order status is simulated; there is no real restaurant dispatch, payment gateway or delivery partner integration.
- G3 push-based order updates are not implemented; current UI refresh is polling/refresh behaviour.
- The checked-in `backend/eval-results.json` is a baseline snapshot. Prefer the full artifact attached to the latest CI run for current per-intent results.
- A passing CI run does not replace live deployment, MCP Inspector, two-user isolation and adversarial acceptance tests.

## Walkthrough preparation

**Why does the confirmation ID live in code?** Because confirmation is a security boundary, not a conversational promise. The backend creates a random ID and stores its owner, expiry, used state and cart snapshot. The model or an external MCP client cannot bypass that state by saying “yes” or inventing an ID.

**How does Genie decide whether to ask or act?** It acts only when the user intent and target are sufficiently specific, and it uses current menu/cart state. It asks when the target/action is ambiguous, a constraint cannot be met, or explicit approval is missing. Deterministic preflight and commerce validation run before mutation.

**Describe an evaluation failure and the change.** In multi-turn cart-edit regression testing, “remove that” was unsafe with multiple cart items. The agent could not safely infer the target. We added a server-side ambiguity preflight that refuses the mutation and asks the user to name the exact item. A noun-only clarification such as “paneer” also does not satisfy a question that requires both item and action. This is covered by regression tests and the ambiguity-guard change.

## License and dataset

Use the challenge-provided dataset only under the terms supplied with the challenge package. Add a repository license only if you have the rights to license all included code and data.
