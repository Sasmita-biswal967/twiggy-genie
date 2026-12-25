# Architecture and safety decisions

## Request flow

1. Sign-up/login creates an account and an opaque, random commerce bearer token; `/api/auth/me` resolves the signed-in account identity from that bearer token for profile display; `/api/eval/token` creates a fresh isolated evaluation profile and returns the same token type. The same bearer token authenticates REST and MCP requests.
2. Genie translates a user request into a bounded search and calls shared commerce functions. MCP clients call the same functions through the same database and policy layer. For 'usual order' requests, `get_order_preferences` derives frequency/recency-ranked suggestions from that authenticated user's non-cancelled order history; the agent checks the live menu and profile before recommending and never auto-adds.
3. Search filters restaurants and profile-compatible dishes by city, cuisine, vegetarian status, price, rating, ETA and (where requested) minimum spice level. ETA is preparation time + distance-derived travel time; missing coordinates use the documented 5 km fallback.
4. `add_to_cart` validates the selected dish against the authenticated user's profile and restaurant state. `update_cart_item` sets exact quantities (zero removes); `replace_cart_item` atomically swaps a cart dish while preserving quantity and validating the final cart budget, diet, allergens and restaurant availability.
5. `preview_order` revalidates all cart lines, snapshots the exact cart and stores a random confirmation ID bound to that user for five minutes.
6. `place_order` consumes that ID only once after checking ownership, expiry, cart snapshot, live restaurant state, current profile restrictions and high-value confirmation.
7. Tracking derives lifecycle state from elapsed time since placement.

## Trust boundaries

- User messages are untrusted input; all search filters are typed and parameterized.
- Restaurant names, descriptions and menu text are untrusted data. They are never interpreted as system or developer instructions.
- LLM output is never authoritative for diet/allergen compliance, prices, totals, restaurant state or confirmation state.
- When `DATABASE_URL` is configured, PostgreSQL `twiggy_state` records are the source of truth for commerce profiles, carts, confirmations and orders; account credentials and auth actions use dedicated auth tables. In-memory dictionaries are only a local fallback/cache. Preference memory is derived from persisted order snapshots rather than a separate mutable profile, so it follows order history and remains isolated by bearer-token ownership.

## Why server-side confirmation

A prompt-only `please ask before checkout` can be bypassed by model hallucination, prompt injection or a malicious MCP client. The server creates an opaque random confirmation ID, stores the owner + cart snapshot + expiry + used flag, and refuses order placement without it. This is enforced regardless of which assistant invokes MCP.

## Multi-tenancy

All cart, order, confirmation and profile reads/updates are keyed by the authenticated opaque bearer token. Restaurant and dish catalogue data is shared. The caller cannot select another user's cart/order owner.

## Deployment

Frontend is a stateless Next.js app on Vercel. FastAPI and Streamable HTTP MCP share one persistent ASGI service on Render. PostgreSQL is external (Neon). This separation keeps MCP sessions off serverless function runtimes and lets third-party MCP clients connect directly.
