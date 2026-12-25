from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import commerce as c
from .auth import router as auth_router


@asynccontextmanager
async def app_lifespan(application: FastAPI):
    # A mounted ASGI sub-application does not run its own lifespan.
    # Start the MCP session manager from the parent FastAPI application.
    # Only start the manager if the Streamable HTTP app was built
    # successfully. FastMCP may exist even when app construction failed.
    if mcp_app is not None:
        async with mcp.session_manager.run():
            yield
    else:
        yield


app = FastAPI(
    title="Twiggy Genie Commerce + MCP",
    version="1.0.1",
    lifespan=app_lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:3000").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Mcp-Session-Id"],
)


def auth(authorization: str | None):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Bearer token required")
    token = authorization.split(" ", 1)[1]
    try:
        c.profile_for(token)
    except c.CommerceError as exc:
        raise HTTPException(401, str(exc))
    return token


class Profile(BaseModel):
    diet: str = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: int = 500
    address: str = ""
    lat: float | None = None
    lng: float | None = None

class ProfileUpdate(BaseModel):
    diet: str | None = None
    allergens: list[str] | None = Field(default=None, max_length=50)
    city: str | None = Field(default=None, min_length=1, max_length=100)
    budget: int | None = Field(default=None, ge=1, le=100000)
    address: str | None = Field(default=None, max_length=500)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)


class Add(BaseModel):
    dish_id: str
    quantity: int = Field(default=1, ge=1, le=50)


class CartItemUpdate(BaseModel):
    dish_id: str
    quantity: int = Field(ge=0, le=50)


class Place(BaseModel):
    confirmation_id: str
    high_value_approval: bool = False


class OrderReq(BaseModel):
    order_id: str


@app.get("/health")
def health():
    return {"status": "ok", "restaurants": len(c.RESTAURANTS), "dishes": len(c.DISHES)}


@app.post("/api/eval/token")
def eval_token(profile: Profile):
    if profile.diet not in {"veg", "jain", "eggetarian", "nonveg"}:
        raise HTTPException(422, "Unsupported diet")
    return {"token": c.create_profile(profile.model_dump())}


@app.post("/api/auth/signup")
def signup(profile: Profile):
    return {"token": c.create_profile(profile.model_dump()), "profile": profile.model_dump()}


@app.get("/api/profile")
def get_profile(authorization: str | None = Header(default=None)):
    return c.profile_for(auth(authorization))


@app.patch("/api/profile")
def update_profile(payload: ProfileUpdate, authorization: str | None = Header(default=None)):
    token = auth(authorization)
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "Provide at least one profile field to update")
    if any(key in changes and changes[key] is None for key in ("diet", "allergens", "city", "budget")):
        raise HTTPException(422, "Diet, allergens, city and budget cannot be null")
    if "diet" in changes and changes["diet"] not in {"veg", "jain", "eggetarian", "nonveg"}:
        raise HTTPException(422, "Unsupported diet")
    if "allergens" in changes:
        if any(not isinstance(item, str) or not item.strip() or len(item.strip()) > 60 for item in changes["allergens"]):
            raise HTTPException(422, "Each allergen must contain 1 to 60 characters")
        changes["allergens"] = sorted({c.norm(item) for item in changes["allergens"]})
    if "city" in changes:
        changes["city"] = changes["city"].strip()
        if not changes["city"]:
            raise HTTPException(422, "City cannot be empty")
    if "address" in changes:
        changes["address"] = changes["address"].strip()
    if ("lat" in changes) != ("lng" in changes):
        raise HTTPException(422, "Latitude and longitude must be updated together")
    profile = c.profile_for(token)
    updated = {**profile, **changes}
    c.TOKENS[token] = updated
    c._save_record("profile", token, updated)
    return updated


@app.get("/api/restaurants")
def restaurants(
    cuisine: str | None = None,
    veg_only: bool = False,
    max_price: float | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    min_spice_level: int | None = None,
    authorization: str | None = Header(default=None),
):
    try:
        return {"restaurants": c.search_restaurants(auth(authorization), cuisine, veg_only, max_price, min_rating, max_eta, min_spice_level)}
    except c.CommerceError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, authorization: str | None = Header(default=None)):
    try:
        return c.get_menu(auth(authorization), restaurant_id)
    except c.CommerceError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/cart/items")
def add(item: Add, authorization: str | None = Header(default=None)):
    try:
        return c.add_to_cart(auth(authorization), item.dish_id, item.quantity)
    except c.CommerceError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/cart/items/update")
def update_cart_item(body: CartItemUpdate, authorization: str | None = Header(default=None)):
    try:
        return c.set_cart_item_quantity(auth(authorization), body.dish_id, body.quantity)
    except c.CommerceError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/cart")
def cart(authorization: str | None = Header(default=None)):
    try:
        return c.view_cart(auth(authorization))
    except c.CommerceError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/orders/preview")
def preview(authorization: str | None = Header(default=None)):
    try:
        return c.preview_order(auth(authorization))
    except c.CommerceError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/orders/place")
def place(body: Place, authorization: str | None = Header(default=None)):
    try:
        return c.place_order(auth(authorization), body.confirmation_id, body.high_value_approval)
    except c.CommerceError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/orders")
def order_history(authorization: str | None = Header(default=None)):
    try:
        return {"orders": c.list_orders(auth(authorization))}
    except c.CommerceError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/orders/{order_id}")
def track(order_id: str, authorization: str | None = Header(default=None)):
    try:
        return c.track_order(auth(authorization), order_id)
    except c.CommerceError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/orders/cancel")
def cancel(body: OrderReq, authorization: str | None = Header(default=None)):
    try:
        return c.cancel_order(auth(authorization), body.order_id)
    except c.CommerceError as exc:
        raise HTTPException(400, str(exc))


# Streamable HTTP MCP endpoint. The same domain functions power REST and MCP.
MCP_AVAILABLE = False
MCP_IMPORT_ERROR: str | None = None
mcp_app = None

try:
    from mcp.server.fastmcp import FastMCP, Context
    from mcp.server.transport_security import TransportSecuritySettings

    # In MCP Python SDK 1.x, transport security is configured on FastMCP
    # itself; streamable_http_app() takes no transport_security argument.
    mcp_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[
            "twiggy-genie-api-bw1z.onrender.com",
            "twiggy-genie-api-bw1z.onrender.com:*",
        ],
        allowed_origins=[
            origin.strip()
            for origin in os.getenv("MCP_ALLOWED_ORIGINS", "").split(",")
            if origin.strip()
        ],
    )
    mcp = FastMCP(
        "Twiggy Genie",
        stateless_http=True,
        json_response=True,
        transport_security=mcp_security,
    )

    def mcp_token(ctx: Context) -> str:
        request = ctx.request_context.request
        value = request.headers.get("authorization", "")
        if not value.lower().startswith("bearer "):
            raise ValueError("Bearer token required")
        token = value.split(" ", 1)[1]
        c.profile_for(token)
        return token

    @mcp.tool()
    def search_restaurants(
        ctx: Context,
        cuisine: Optional[str] = None,
        veg_only: bool = False,
        max_price: Optional[float] = None,
        min_rating: Optional[float] = None,
        max_eta: Optional[int] = None,
        min_spice_level: Optional[int] = None,
    ) -> list[dict]:
        """Search restaurants in the authenticated user's city with dietary, price, rating, ETA and minimum spice-level filters (1–5)."""
        return c.search_restaurants(mcp_token(ctx), cuisine, veg_only, max_price, min_rating, max_eta, min_spice_level)

    @mcp.tool()
    def get_menu(ctx: Context, restaurant_id: str) -> dict:
        """Get a restaurant menu filtered against the authenticated user's diet and allergens."""
        return c.get_menu(mcp_token(ctx), restaurant_id)

    @mcp.tool()
    def add_to_cart(ctx: Context, dish_id: str, quantity: int = 1) -> dict:
        """Add a safe dish to the authenticated user's cart."""
        return c.add_to_cart(mcp_token(ctx), dish_id, quantity)

    @mcp.tool()
    def update_cart_item(ctx: Context, dish_id: str, quantity: int) -> dict:
        """Set a cart item's quantity exactly; quantity 0 removes it. Rechecks budget, diet, allergens and restaurant availability."""
        return c.set_cart_item_quantity(mcp_token(ctx), dish_id, quantity)

    @mcp.tool()
    def replace_cart_item(ctx: Context, old_dish_id: str, new_dish_id: str) -> dict:
        """Atomically replace a cart dish while preserving quantity and enforcing diet, allergens, restaurant availability and final budget."""
        return c.replace_cart_item(mcp_token(ctx), old_dish_id, new_dish_id)

    @mcp.tool()
    def get_order_preferences(ctx: Context, restaurant_name: Optional[str] = None,
                              limit: int = 5) -> dict:
        """Retrieve this authenticated user's most frequently ordered dishes from non-cancelled orders, optionally filtered by restaurant."""
        return c.get_order_preferences(mcp_token(ctx), restaurant_name, limit)

    @mcp.tool()
    def view_cart(ctx: Context) -> dict:
        """View the authenticated user's cart and total."""
        return c.view_cart(mcp_token(ctx))

    @mcp.tool()
    def preview_order(ctx: Context) -> dict:
        """Create a short-lived confirmation id. Always show the preview and wait for explicit user approval."""
        return c.preview_order(mcp_token(ctx))

    @mcp.tool()
    def place_order(ctx: Context, confirmation_id: str, high_value_approval: bool = False) -> dict:
        """Place an order only with the valid, unexpired, user-bound confirmation id from preview_order."""
        return c.place_order(mcp_token(ctx), confirmation_id, high_value_approval)

    @mcp.tool()
    def track_order(ctx: Context, order_id: str) -> dict:
        """Track an order belonging to the authenticated user. The time-based simulator advances PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED as estimated delivery time elapses."""
        return c.track_order(mcp_token(ctx), order_id)

    @mcp.tool()
    def cancel_order(ctx: Context, order_id: str) -> dict:
        """Cancel an order belonging to the authenticated user only while it is PLACED or ACCEPTED."""
        return c.cancel_order(mcp_token(ctx), order_id)

    # Keep the MCP app's own /mcp route at the public /mcp path by mounting
    # it at "/" AFTER all REST routes. The parent lifespan starts its session manager.
    mcp_app = mcp.streamable_http_app()
    MCP_AVAILABLE = True
except Exception as exc:
    MCP_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"


@app.get("/api/capabilities")
def capabilities():
    return {
        "mcp_available": MCP_AVAILABLE,
        "mcp_path": "/mcp",
        "mcp_import_error": MCP_IMPORT_ERROR,
    }


from .agent import router as agent_router

app.include_router(agent_router)
app.include_router(auth_router)

# Mount last: Starlette checks routes in order and this root mount is a fallback.
if mcp_app is not None:
    app.mount("/", mcp_app)
