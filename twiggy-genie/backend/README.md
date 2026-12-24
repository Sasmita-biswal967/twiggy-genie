# Twiggy Genie backend

FastAPI commerce API plus Streamable HTTP MCP endpoint at `/mcp`.

## Local setup

```bash
cd backend
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Health: `GET http://localhost:8000/health`.
Create a challenge-compatible bearer token:

```bash
curl -X POST http://localhost:8000/api/eval/token -H "Content-Type: application/json" -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Pass `Authorization: Bearer <token>` to API requests and MCP. Tools: `search_restaurants`, `get_menu`, `add_to_cart`, `update_cart_item`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`. Search supports cuisine, vegetarian, max price, rating, ETA and minimum spice level.

## Safety contract

- User-scoped profiles, carts, confirmations and orders. PostgreSQL is used when `DATABASE_URL` is configured; in-memory dictionaries are the local-development fallback.
- Dietary/allergen checks run in the commerce domain, not in the LLM.
- Closed restaurants cannot accept cart additions.
- `preview_order` returns a user-bound, five-minute confirmation ID tied to a cart hash. Cart edits invalidate it. `place_order` consumes it once.
- Orders above ₹2,000 require `high_value_approval=true` on a second explicit user-approved placement call.
- Restaurant descriptions are never passed as instructions to the model.

## Evaluation status

`python eval.py` executes all 40 supplied intents through the deterministic commerce/tool pipeline and writes `eval-results.json`, plus independent high-value approval and prompt-injection probes. It is reproducible, but it does not measure Gemini reasoning or a live external MCP client; the README at the repository root documents the exact reported scope.
