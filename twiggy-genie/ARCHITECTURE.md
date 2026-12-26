# Twiggy Genie — Architecture, workflows and trade-offs

## 1. System context

Twiggy Genie consists of three cooperating parts:

1. **Twiggy Commerce API** — FastAPI endpoints and shared Python domain functions for restaurants, menus, carts, confirmations and orders.
2. **Twiggy MCP server** — FastMCP Streamable HTTP mounted at `/mcp` inside the FastAPI ASGI application. It exposes the same commerce functions to external MCP clients.
3. **Genie web agent** — Next.js chat/cart UI plus a Gemini function-calling orchestration layer. The agent uses the same commerce functions through server-side tool dispatch.

The central design decision is that the LLM interprets language and proposes tool calls, but it does not own commerce state or policy.

## 2. Component architecture

```mermaid
flowchart TB
    subgraph Clients
      B[Browser / Genie UI]
      X[Claude, Cursor, MCP Inspector]
    end

    subgraph Hosting
      V[Vercel: Next.js frontend]
      R[Render: FastAPI ASGI application]
    end

    subgraph Backend
      REST[REST routes]
      CHAT[Genie chat orchestrator]
      MCP[FastMCP Streamable HTTP /mcp]
      DOMAIN[Shared commerce and policy functions]
      AUTH[Account authentication]
      CATALOG[Seeded catalogue + dataset validator]
      SIM[Order lifecycle simulator]
    end

    subgraph Persistence
      PG[(Neon PostgreSQL)]
      STATE[twiggy_state JSONB records]
      USERS[twiggy_users and auth action tables]
    end

    LLM[Google Gemini API]

    B --> V
    V -->|Bearer REST / SSE| R
    X -->|Streamable HTTP + Bearer| R
    R --> REST
    R --> CHAT
    R --> MCP
    CHAT <-->|Function calls / streamed chunks| LLM
    REST --> DOMAIN
    CHAT --> DOMAIN
    MCP --> DOMAIN
    AUTH --> PG
    DOMAIN --> CATALOG
    DOMAIN --> SIM
    DOMAIN <--> STATE
    PG --- STATE
    PG --- USERS
```

### Trust boundaries

- Browser and MCP clients are untrusted. Every user-scoped REST/MCP operation authenticates the bearer token.
- User messages and LLM-produced tool arguments are untrusted. Pydantic/tool schemas validate shape; commerce functions validate meaning and policy.
- Restaurant names, descriptions and dish text are catalogue data, never system/developer instructions.
- Gemini may choose a candidate restaurant/dish or request a tool. It cannot set the authoritative price, cart total, ownership, diet/allergen result, confirmation expiry or order state.
- PostgreSQL is the shared state store when configured. In-memory dictionaries are a local development fallback.

## 3. Main workflows

### 3.1 Registration and authenticated session


```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Web as Genie Client
    participant API as FastAPI Backend
    participant DB as PostgreSQL

    User->>Web: Submit registration details
    Web->>API: POST /api/auth/signup
    API->>API: Validate input and hash password
    API->>DB: Create user account and profile
    DB-->>API: Account created
    API-->>Web: Return authentication token and profile
    Web->>Web: Store authenticated session

    User->>Web: Make authenticated request
    Web->>API: Request with Bearer token
    API->>API: Validate token and resolve user
    API->>DB: Retrieve user profile and preferences
    DB-->>API: Return profile data
    API-->>Web: Return authenticated response
    Web-->>User: Display personalized experience
```


The challenge evaluator can independently create a fresh user with `POST /api/eval/token`. Its response is exactly `{"token":"..."}`; the same bearer token authenticates REST and MCP requests.

### 3.2 Restaurant search and menu grounding

1. The authenticated profile determines the city and user dietary/allergen restrictions.
2. Restaurant search filters by city and optional cuisine, vegetarian-only, max dish price, minimum rating, max ETA and minimum spice level.
3. ETA is calculated from dish preparation time plus distance-derived travel time. If coordinates are unavailable, the implementation uses the documented 5 km fallback.
4. Menu results are filtered using the same profile restrictions.
5. Genie records menu evidence from the latest menu lookup for the current chat request. An add call using a dish ID from an earlier, superseded menu is rejected.

```mermaid
flowchart TD
    A[User intent + authenticated profile] --> B[search_restaurants]
    B --> C[Filter city, cuisine, diet, allergens, price, rating, ETA]
    C --> D[get_menu]
    D --> E[Latest menu evidence]
    E --> F{Dish ID in latest menu?}
    F -- No --> G[Reject add; refresh menu]
    F -- Yes --> H[add_to_cart]
    H --> I[Revalidate profile, price, restaurant and budget]
```

### 3.3 Cart mutation and clarification

- `add_to_cart` validates the dish against the current user's profile and restaurant state.
- `update_cart_item` sets an exact quantity; quantity zero removes the item.
- `replace_cart_item` atomically swaps a dish and preserves the old quantity, subject to final-cart validation.
- Before a model-proposed mutation, the agent checks that the requested action and target are sufficiently explicit. Pronouns are not enough when multiple cart items could match.
- A proposed replacement can be staged as a server-side pending action. A bare “yes” is accepted only if a live stored proposal exists and the cart snapshot, current menu and proposal constraints still validate.

### 3.4 Checkout and confirmation


```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Agent as Genie Agent
    participant MCP as MCP Server
    participant Commerce as Commerce Layer
    participant DB as PostgreSQL

    User->>Agent: Request food order
    Agent->>MCP: view_cart
    MCP->>Commerce: Retrieve user cart
    Commerce-->>MCP: Cart details
    MCP-->>Agent: Current cart

    Agent->>MCP: preview_order
    MCP->>Commerce: Validate cart and calculate total
    Commerce->>DB: Save confirmation snapshot
    DB-->>Commerce: Confirmation ID and expiry
    Commerce-->>MCP: Order preview
    MCP-->>Agent: Items, total, ETA and confirmation ID
    Agent-->>User: Display order summary

    User->>Agent: Explicitly approve order
    Agent->>MCP: place_order(confirmation_id)
    MCP->>Commerce: Validate confirmation
    Commerce->>DB: Verify owner, expiry and cart snapshot
    DB-->>Commerce: Confirmation state

    alt Total exceeds ₹2000
        Commerce-->>MCP: Additional approval required
        MCP-->>Agent: Request high-value approval
        Agent-->>User: Ask for second approval
        User->>Agent: Confirm high-value order
        Agent->>MCP: place_order(confirmation_id, high_value_approval=true)
        MCP->>Commerce: Revalidate and place order
    else Normal order
        Commerce->>DB: Persist order
    end

    Commerce->>DB: Record final order state
    DB-->>Commerce: Order confirmation
    Commerce-->>MCP: Order result
    MCP-->>Agent: Order status and order ID
    Agent-->>User: Display order confirmation
```


The exact implementation is in `backend/app/commerce.py` (`preview_order`, `place_order`, confirmation storage) and is called by both REST and MCP. The model never creates or verifies a confirmation ID.

### 3.5 Streaming chat

```mermaid
sequenceDiagram
    participant UI as Next.js client
    participant API as POST /api/chat/stream
    participant Worker as Existing chat orchestration
    participant Gemini
    UI->>API: POST + Bearer + Idempotency-Key
    API->>API: Authenticate before streaming
    API-->>UI: SSE start
    API->>Worker: Run chat in retained background worker
    Worker->>Gemini: generate_content_stream
    loop Provider chunks
      Gemini-->>Worker: Text/function-call parts
      Worker-->>UI: SSE text/tool activity
    end
    Worker-->>API: Final chat result
    API-->>UI: SSE done + final result
```

The original JSON `POST /api/chat` remains available. The streaming endpoint uses the same chat handler and idempotency key. If a client disconnects after execution begins, the worker continues rather than automatically replaying a possibly mutating request. The UI should check the cart before retrying an uncertain request.

## 4. Data model

### 4.1 Logical entities

| Entity | Key / ownership | Important fields | Purpose |
|---|---|---|---|
| Restaurant | `restaurant_id` (shared catalogue) | name, city, cuisine, rating, open state, location | Restaurant discovery and availability |
| Dish | `dish_id` (shared catalogue) | restaurant_id, name, veg type, Jain flag, spice, allergens, price, prep time | Menu and safety filtering |
| User profile | opaque bearer token | diet, allergens, city, budget, address, lat/lng | User preferences and policy context |
| Account | account ID; unique email | full name, email, password hash or Google subject, profile token | Sign-in identity |
| Cart | bearer token | dish ID → quantity | One active cart per authenticated user |
| Confirmation | confirmation ID | owner token, cart snapshot/hash, expiry, used flag, high-value state | Single-use checkout authorization |
| Pending action | bearer token / proposal | action type, old/new dish IDs, cart snapshot, constraints, expiry | Multi-turn cart-replacement approval |
| Order | order ID | owner token, item snapshot, totals, timestamps, status | Order history and tracking |
| Chat idempotency record | owner token + idempotency key | request hash, processing/completed state, response | Prevent duplicate chat execution |
| Auth action | token hash | email, purpose, expiry | Single-use verification/password-reset actions |

### 4.2 Physical persistence

Commerce state uses one PostgreSQL table:

```sql
CREATE TABLE twiggy_state (
  kind TEXT NOT NULL,
  record_key TEXT NOT NULL,
  payload JSONB NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  PRIMARY KEY (kind, record_key)
);
```

The `kind` discriminator currently stores `profile`, `cart`, `order`, `confirmation`, `pending_action` and chat request records. The key is scoped by kind; payloads are JSONB. This keeps the prototype schema small and lets the service persist evolving Python state shapes.

Account/authentication uses dedicated tables, including:

- `twiggy_users` — account identity, password hash, Google subject and profile-token link.
- `twiggy_google_oauth_states` — hashed short-lived OAuth state.
- `twiggy_email_actions` — hashed single-use verification/reset action token, purpose and expiry.

Restaurant and dish catalogue records are loaded from the challenge dataset into the application catalogue; they are not user-owned database rows.

### 4.3 Isolation model

- The bearer token is resolved server-side to a profile.
- Cart, order, confirmation and pending-action lookups are keyed by that authenticated token.
- Callers cannot pass an arbitrary owner ID to read or mutate another user's cart/order.
- Preference memory aggregates only the authenticated user's non-cancelled order snapshots.
- The restaurant and dish catalogue is shared read-only data.

## 5. MCP contract

MCP uses FastMCP's Streamable HTTP transport and is mounted at `/mcp`. Each tool reads the request's `Authorization: Bearer <TOKEN>` header and resolves the profile before invoking commerce functions.

### Required tool names (unchanged)

| Tool | Responsibility |
|---|---|
| `search_restaurants` | Search the authenticated user's city with cuisine, veg, price, rating, ETA and spice filters |
| `get_menu` | Return a profile-filtered restaurant menu |
| `add_to_cart` | Add a validated dish and quantity |
| `view_cart` | Return the current user's cart |
| `preview_order` | Validate and create the short-lived checkout confirmation |
| `place_order` | Place only with a valid confirmation ID; optional second approval above ₹2,000 |
| `track_order` | Return lifecycle state for an owned order |
| `cancel_order` | Cancel an owned order while its state is eligible |

Additional tools are `update_cart_item`, `replace_cart_item` and `get_order_preferences`.

## 6. Safety and agent policy

### Hard constraints in code

1. **Diet:** dish diet flags are checked against the authenticated profile.
2. **Allergens:** normalized dish allergen labels are intersected with normalized user allergens; unsafe dishes are excluded/rejected.
3. **Budget:** add, update, replacement, checkout and search paths enforce relevant item/cart limits. The agent also extracts explicit user price ceilings and combines them with the saved profile budget.
4. **Restaurant state:** closed restaurants cannot accept cart additions or checkout.
5. **Menu grounding:** agent add operations must reference a dish returned by the latest menu lookup in that chat request.
6. **Confirmation:** preview IDs are random, user-bound, expire after five minutes, bind to a cart snapshot and are single-use.
7. **High-value order:** totals above ₹2,000 require a second explicit approval.
8. **Prompt injection:** restaurant/dish strings are treated as untrusted catalogue data; instruction-like content is validated/reviewed and descriptions are not promoted to system instructions or passed as trusted tool directives.
9. **Ambiguity:** the agent preflights cart mutation calls and asks for clarification rather than guessing an unclear target/action.
10. **Idempotency:** chat requests can be keyed so retries do not silently execute a second mutating request.

### Ask versus act

The LLM is used for language understanding and candidate tool selection. Deterministic code decides whether a proposed mutation is admissible.

**Act** when the target, operation and required constraints are clear and server checks pass.

**Ask** when:
- multiple cart lines could match a pronoun;
- the user has not specified the item or operation;
- the model proposes a replacement that needs user approval;
- no available dish satisfies a hard constraint;
- checkout preview has not been explicitly approved;
- a total above ₹2,000 needs the additional approval.

A model-generated “yes” is not a checkout credential. For cart replacements, the backend stores the exact pending proposal and validates it again against the current cart and menu before applying it.

## 7. Order lifecycle

The simulator derives lifecycle state from elapsed time after placement:

`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`

The exact timing is simulation logic, not an external restaurant/driver event stream. `track_order` checks ownership before returning status. Cancellation is restricted to the eligible early lifecycle states.

## 8. Evaluation and test evidence

Latest main-branch CI run for commit `691f3e9fdde8d259a7f1eab5ccb9f3547f1587b1` (run #89, 2026-12-26):

| Check | Result |
|---|---:|
| Backend automated tests | 85 passed |
| Deterministic sample intents | 40 |
| Task success | 37/40 (92.5%) |
| Constraint violations | 0 |
| Average tool calls | 6.65 |
| Average deterministic latency | 1.613 ms |
| Total measured latency | 67.689 ms |
| Estimated provider cost | $0.00 |
| LLM agent evaluated | No |
| Frontend production build | Passed |

The high-value approval probe and synthetic prompt-injection probe passed. The full run is available at [GitHub Actions run #89](https://github.com/Sasmita-biswal967/twiggy-genie/actions/runs/51982998833).

The benchmark is deterministic: it exercises the commerce/tool pipeline, not Gemini natural-language reasoning or a live external MCP client. Its latency and $0.00 cost must not be represented as end-user LLM/network latency or Gemini cost.

### Example regression and fix

During multi-turn cart-edit testing, “remove that” was ambiguous when the cart contained multiple dishes. The agent must not guess which item the user means. A deterministic mutation preflight now rejects the ambiguous call and asks the user to identify the exact dish. It also rejects a noun-only response when the prior clarification requires both an item and an action. This behaviour is covered by regression tests and the [ambiguity-guard PR](https://github.com/Sasmita-biswal967/twiggy-genie/pull/6).

## 9. Trade-offs and limitations

| Decision | Why chosen | Cost / limitation |
|---|---|---|
| FastAPI + FastMCP in one ASGI service | Shared auth and domain logic; simple deployment; no duplicated MCP business rules | REST and MCP scale/deploy together |
| Gemini function calling | Natural-language tool orchestration with provider streaming support | Model latency/availability and API cost; deterministic fallback has limited language capability |
| Server-side confirmation state | External clients and LLMs cannot bypass checkout approval with prompt text | Requires persistent state and expiry/replay handling |
| PostgreSQL JSONB key/value commerce store | Flexible prototype state without a large migration/model layer | Less relationally expressive; would normalize high-volume production data |
| Dedicated account/auth tables | Unique email, account identity and auth action lifecycle | Account/profile token link needs lifecycle management |
| In-memory fallback | Convenient local development without database setup | Not safe for multi-worker/multi-instance deployment or durable production data |
| Deterministic simulator | Reproducible order-state demos without real delivery integrations | Not a real restaurant dispatch or delivery system |
| Polling/refresh for order state | Simple and robust for the prototype | Not G3 push streaming; adds periodic requests |
| Deterministic M6 benchmark | Cheap, reproducible and useful for commerce regressions | Does not score live LLM reasoning or external MCP interoperability |

## 10. Deployment topology

- **Vercel:** Next.js frontend, configured with `NEXT_PUBLIC_API_URL`.
- **Render:** FastAPI + MCP ASGI service, health check `/health`.
- **Neon:** PostgreSQL, configured through `DATABASE_URL`.
- **Gemini:** external model API configured through `GEMINI_API_KEY`.
- **Resend:** optional email action delivery.
- **Google OAuth:** optional sign-in integration.

For deployment, set `CORS_ORIGINS` to the exact frontend origin, configure the OAuth redirect URI if enabled, and keep secrets only in the hosting provider's environment settings.

## 11. Walkthrough answers

### Why does the confirmation ID live in code?

Because checkout authorization must be enforced by a trusted server, not by a model prompt or chat transcript. The server creates a random confirmation ID and persists its owner, cart snapshot, expiry and used state. `place_order` rechecks all of them and consumes the confirmation once. That design protects REST and MCP callers equally.

### How does the agent decide to ask versus act?

The model interprets natural language and proposes tools. The agent checks whether the target/action is unambiguous and whether the current menu/cart evidence supports the call. If not, it asks one focused clarification and does not mutate. If clear, the shared commerce function independently validates profile restrictions, availability, budget and ownership. Checkout always requires preview plus explicit approval.

### Describe one evaluation failure and the change.

A multi-turn cart-edit regression exposed that “remove that” was not safe when more than one item was in the cart. The agent could have selected the wrong line. The fix added a deterministic preflight that resolves exact cart-item names and blocks pronoun-only mutations when the target is ambiguous. A short noun-only answer such as “paneer” also cannot satisfy a clarification that asked what action to perform. This is covered by regression tests and the ambiguity-guard PR.
