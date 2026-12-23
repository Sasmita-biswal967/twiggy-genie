"""Twiggy commerce domain. Dataset text is untrusted display data, never instructions."""
from __future__ import annotations

import hashlib
import json
import math
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DATA = Path(__file__).resolve().parents[1] / "data"
RESTAURANTS = {x["id"]: x for x in json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))}
DISHES = {x["id"]: x for x in json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))}

# These dictionaries are a local-development fallback and an in-process cache.
# When DATABASE_URL is configured, PostgreSQL is the source of truth.
TOKENS: dict[str, dict] = {}
CARTS: dict[str, dict[str, int]] = {}
ORDERS: dict[str, dict] = {}
CONFIRMATIONS: dict[str, dict] = {}
CHAT_REQUESTS: dict[str, dict] = {}
_DB_READY = False


class CommerceError(ValueError):
    pass


ALIASES = {
    "peanut": "peanuts", "groundnut": "peanuts",
    "milk": "dairy", "lactose": "dairy",
    "prawn": "shellfish", "shrimp": "shellfish",
    "cashew": "tree_nuts", "almond": "tree_nuts", "walnut": "tree_nuts",
    "tree_nut": "tree_nuts", "tree_nuts": "tree_nuts",
    "soya": "soy", "soybean": "soy",
}


def norm(v: str) -> str:
    v = v.strip().lower().replace(" ", "_").replace("-", "_")
    return ALIASES.get(v, v)


def _db_url() -> str | None:
    return os.getenv("DATABASE_URL") or None


def _db_connect():
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError("DATABASE_URL is set but psycopg is not installed") from exc
    return psycopg.connect(_db_url(), connect_timeout=10)


def _ensure_db(conn) -> None:
    global _DB_READY
    if _DB_READY:
        return
    conn.execute("""
        CREATE TABLE IF NOT EXISTS twiggy_state (
            kind TEXT NOT NULL,
            record_key TEXT NOT NULL,
            payload JSONB NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (kind, record_key)
        )
    """)
    _DB_READY = True


def _refresh_state() -> None:
    """Reload shared state so any Render instance sees the same user data."""
    if not _db_url():
        return
    with _db_connect() as conn:
        _ensure_db(conn)
        rows = conn.execute(
            "SELECT kind, record_key, payload::text FROM twiggy_state"
        ).fetchall()

    TOKENS.clear()
    CARTS.clear()
    ORDERS.clear()
    CONFIRMATIONS.clear()
    for kind, key, raw in rows:
        value = json.loads(raw)
        if kind == "profile":
            TOKENS[key] = value
        elif kind == "cart":
            CARTS[key] = value
        elif kind == "order":
            ORDERS[key] = value
        elif kind == "confirmation":
            value["expires"] = datetime.fromisoformat(value["expires"])
            CONFIRMATIONS[key] = value


def _save_record(kind: str, key: str, value: dict) -> None:
    if not _db_url():
        return
    payload = dict(value)
    if kind == "confirmation" and isinstance(payload.get("expires"), datetime):
        payload["expires"] = payload["expires"].isoformat()
    with _db_connect() as conn:
        _ensure_db(conn)
        conn.execute(
            """INSERT INTO twiggy_state(kind, record_key, payload)
               VALUES (%s, %s, %s::jsonb)
               ON CONFLICT (kind, record_key)
               DO UPDATE SET payload=EXCLUDED.payload, updated_at=NOW()""",
            (kind, key, json.dumps(payload)),
        )



def claim_chat_request(token: str, idempotency_key: str, request_hash: str) -> dict:
    """Atomically reserve a chat request, or return its prior result."""
    record_key = hashlib.sha256(f"{token}:{idempotency_key}".encode()).hexdigest()
    if not _db_url():
        existing = CHAT_REQUESTS.get(record_key)
        if existing:
            if existing["request_hash"] != request_hash:
                raise CommerceError("Idempotency-Key was already used with different request content")
            return dict(existing)
        record = {"request_hash": request_hash, "status": "in_progress", "response": None}
        CHAT_REQUESTS[record_key] = record
        return dict(record)

    with _db_connect() as conn:
        _ensure_db(conn)
        payload = {"request_hash": request_hash, "status": "in_progress", "response": None}
        inserted = conn.execute(
            """INSERT INTO twiggy_state(kind, record_key, payload)
               VALUES ('chat_request', %s, %s::jsonb)
               ON CONFLICT (kind, record_key) DO NOTHING
               RETURNING record_key""",
            (record_key, json.dumps(payload)),
        ).fetchone()
        row = conn.execute(
            "SELECT payload::text FROM twiggy_state WHERE kind='chat_request' AND record_key=%s",
            (record_key,),
        ).fetchone()
    record = json.loads(row[0])
    if record["request_hash"] != request_hash:
        raise CommerceError("Idempotency-Key was already used with different request content")
    return record


def complete_chat_request(token: str, idempotency_key: str, request_hash: str,
                          response: dict) -> None:
    """Persist the response for safe replay of the same chat request."""
    record_key = hashlib.sha256(f"{token}:{idempotency_key}".encode()).hexdigest()
    record = {"request_hash": request_hash, "status": "complete", "response": response}
    if not _db_url():
        CHAT_REQUESTS[record_key] = record
        return
    with _db_connect() as conn:
        _ensure_db(conn)
        conn.execute(
            """UPDATE twiggy_state SET payload=%s::jsonb, updated_at=NOW()
               WHERE kind='chat_request' AND record_key=%s""",
            (json.dumps(record), record_key),
        )


def profile_for(token: str) -> dict:
    _refresh_state()
    if token not in TOKENS:
        raise CommerceError("Invalid bearer token")
    return TOKENS[token]


def create_profile(profile: dict) -> str:
    _refresh_state()
    token = secrets.token_urlsafe(32)
    TOKENS[token] = {
        "diet": profile.get("diet", "veg"),
        "allergens": [norm(x) for x in profile.get("allergens", [])],
        "city": profile.get("city", "Bengaluru"),
        "budget": int(profile.get("budget", 500)),
        "address": profile.get("address", ""),
        "lat": profile.get("lat"),
        "lng": profile.get("lng"),
    }
    CARTS[token] = {}
    _save_record("profile", token, TOKENS[token])
    _save_record("cart", token, CARTS[token])
    return token


def allowed(d: dict, p: dict) -> bool:
    diet = p["diet"]
    vt = d["veg_type"]
    if diet in ("veg", "jain") and vt != "veg":
        return False
    if diet == "jain" and not d.get("jain_friendly", False):
        return False
    if diet == "eggetarian" and vt == "nonveg":
        return False
    allergens = {norm(x) for x in d.get("allergens", [])}
    if set(p["allergens"]) & allergens:
        return False
    return True


def distance_km(a_lat, a_lng, b_lat, b_lng):
    if None in (a_lat, a_lng, b_lat, b_lng):
        return 5.0
    r = 6371
    p1 = math.radians(a_lat)
    p2 = math.radians(b_lat)
    dp = math.radians(b_lat - a_lat)
    dl = math.radians(b_lng - a_lng)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def restaurant_eta(r: dict, p: dict, prep: int) -> int:
    km = distance_km(r["lat"], r["lng"], p.get("lat"), p.get("lng"))
    return int(prep + math.ceil(km / 0.35))


def _validate_search_filters(max_price: float | None, min_rating: float | None,
                            max_eta: int | None) -> None:
    """Reject impossible search filters instead of silently returning no matches."""
    if max_price is not None:
        if isinstance(max_price, bool) or not math.isfinite(max_price) or max_price < 0:
            raise CommerceError("max_price must be a finite number greater than or equal to 0")
    if min_rating is not None:
        if isinstance(min_rating, bool) or not math.isfinite(min_rating) or not 0 <= min_rating <= 5:
            raise CommerceError("min_rating must be between 0 and 5")
    if max_eta is not None:
        if isinstance(max_eta, bool) or max_eta < 0:
            raise CommerceError("max_eta must be an integer greater than or equal to 0")


def search_restaurants(token: str, cuisine: str | None = None, veg_only: bool = False,
                       max_price: float | None = None, min_rating: float | None = None,
                       max_eta: int | None = None) -> list[dict]:
    _validate_search_filters(max_price, min_rating, max_eta)
    p = profile_for(token)
    out = []
    for r in RESTAURANTS.values():
        if r["city"].lower() != p["city"].lower():
            continue
        if cuisine and cuisine.lower() not in r["cuisine"].lower():
            continue
        if min_rating is not None and r["rating"] < min_rating:
            continue
        menu = [d for d in DISHES.values() if d["restaurant_id"] == r["id"]
                and allowed(d, p) and (not veg_only or d["veg_type"] == "veg")]
        if not menu:
            continue
        if max_price is not None and min(d["price"] for d in menu) > max_price:
            continue
        eta = min(restaurant_eta(r, p, d["prep_minutes"]) for d in menu)
        if max_eta is not None and eta > max_eta:
            continue
        out.append({
            "id": r["id"], "name": r["name"], "city": r["city"],
            "cuisine": r["cuisine"], "rating": r["rating"],
            "is_open": r["is_open"], "price_band": r["price_band"],
            "eta_minutes": eta,
        })
    return sorted(out, key=lambda x: (not x["is_open"], -x["rating"], x["eta_minutes"]))


def get_menu(token: str, restaurant_id: str) -> dict:
    p = profile_for(token)
    if restaurant_id not in RESTAURANTS:
        raise CommerceError("Restaurant not found")
    r = RESTAURANTS[restaurant_id]
    dishes = []
    for d in DISHES.values():
        if d["restaurant_id"] == restaurant_id and allowed(d, p):
            dishes.append({**d, "eta_minutes": restaurant_eta(r, p, d["prep_minutes"])})
    return {
        "restaurant": {"id": r["id"], "name": r["name"], "city": r["city"],
                       "cuisine": r["cuisine"], "rating": r["rating"], "is_open": r["is_open"]},
        "dishes": dishes,
    }


def add_to_cart(token: str, dish_id: str, quantity: int = 1) -> dict:
    p = profile_for(token)
    if quantity < 1 or quantity > 50:
        raise CommerceError("Quantity must be between 1 and 50")
    d = DISHES.get(dish_id)
    if not d:
        raise CommerceError("Dish not found")
    r = RESTAURANTS[d["restaurant_id"]]
    if not r["is_open"]:
        raise CommerceError("Restaurant is closed and cannot accept orders")
    if not allowed(d, p):
        raise CommerceError("Dish violates your dietary or allergen profile")
    cart = CARTS.setdefault(token, {})
    cart[dish_id] = cart.get(dish_id, 0) + quantity
    _save_record("cart", token, cart)
    return view_cart(token)


def view_cart(token: str) -> dict:
    profile = profile_for(token)
    items = []
    total = 0
    max_eta = 0
    for did, q in CARTS.setdefault(token, {}).items():
        d = DISHES[did]
        r = RESTAURANTS[d["restaurant_id"]]
        line = d["price"] * q
        total += line
        eta = restaurant_eta(r, profile, d["prep_minutes"])
        max_eta = max(max_eta, eta)
        items.append({
            "dish_id": did, "name": d["name"], "restaurant_id": r["id"],
            "restaurant": r["name"], "quantity": q, "unit_price": d["price"],
            "line_total": line, "eta_minutes": eta,
        })
    return {"items": items, "total": total, "eta_minutes": max_eta, "empty": not items}


def preview_order(token: str) -> dict:
    cart = view_cart(token)
    if cart["empty"]:
        raise CommerceError("Cart is empty")
    for item in cart["items"]:
        if not RESTAURANTS[item["restaurant_id"]]["is_open"]:
            raise CommerceError("A restaurant in the cart is closed")
    cid = secrets.token_urlsafe(18)
    digest = hashlib.sha256(json.dumps(CARTS[token], sort_keys=True).encode()).hexdigest()
    confirmation = {
        "token": token, "digest": digest,
        "expires": datetime.now(timezone.utc) + timedelta(minutes=5), "used": False,
    }
    CONFIRMATIONS[cid] = confirmation
    _save_record("confirmation", cid, confirmation)
    return {
        "confirmation_id": cid, "expires_in_seconds": 300,
        "requires_extra_confirmation": cart["total"] > 2000,
        "cart": cart,
        "message": "Ask the user to explicitly confirm this exact order. Do not place it yet.",
    }


def place_order(token: str, confirmation_id: str, high_value_approval: bool = False) -> dict:
    profile_for(token)
    confirmation = CONFIRMATIONS.get(confirmation_id)
    if (not confirmation or confirmation["token"] != token or confirmation["used"]
            or confirmation["expires"] < datetime.now(timezone.utc)):
        raise CommerceError("Invalid, expired, or already-used confirmation_id; preview again")
    digest = hashlib.sha256(json.dumps(CARTS.get(token, {}), sort_keys=True).encode()).hexdigest()
    if digest != confirmation["digest"]:
        raise CommerceError("Cart changed after preview; preview again")
    cart = view_cart(token)
    if cart["total"] > 2000 and not high_value_approval:
        raise CommerceError("Order exceeds ₹2,000. Ask for a second explicit approval and retry with high_value_approval=true")
    confirmation = CONFIRMATIONS[confirmation_id]
    confirmation["used"] = True
    _save_record("confirmation", confirmation_id, confirmation)
    oid = "TG-" + secrets.token_hex(4).upper()
    order = {
        "order_id": oid, "token": token, "status": "confirmed",
        "cart": cart, "created_at": datetime.now(timezone.utc).isoformat(),
    }
    ORDERS[oid] = order
    CARTS[token] = {}
    _save_record("order", oid, order)
    _save_record("cart", token, CARTS[token])
    return {"order_id": oid, "status": "confirmed", "total": cart["total"],
            "eta_minutes": cart["eta_minutes"]}


def track_order(token: str, order_id: str) -> dict:
    profile_for(token)
    order = ORDERS.get(order_id)
    if not order or order["token"] != token:
        raise CommerceError("Order not found")
    return {k: v for k, v in order.items() if k != "token"}


def cancel_order(token: str, order_id: str) -> dict:
    profile_for(token)
    order = ORDERS.get(order_id)
    if not order or order["token"] != token:
        raise CommerceError("Order not found")
    if order["status"] in ("delivered", "cancelled"):
        raise CommerceError("Order cannot be cancelled")
    order["status"] = "cancelled"
    _save_record("order", order_id, order)
    return {"order_id": order_id, "status": "cancelled"}
