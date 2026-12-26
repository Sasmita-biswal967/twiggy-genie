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
PENDING_ACTIONS: dict[str, dict] = {}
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
    PENDING_ACTIONS.clear()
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
        elif kind == "pending_action":
            PENDING_ACTIONS[key] = value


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
            return {**existing, "_created": False}
        record = {"request_hash": request_hash, "status": "in_progress", "response": None}
        CHAT_REQUESTS[record_key] = record
        return {**record, "_created": True}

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
    return {**record, "_created": inserted is not None}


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



def stage_pending_action(token: str, action: dict) -> dict:
    """Persist one exact, user-scoped cart action awaiting explicit confirmation."""
    profile_for(token)
    required = ("type", "old_dish_id", "new_dish_id", "restaurant_id")
    if any(not action.get(key) for key in required):
        raise CommerceError("Pending cart action is missing required identifiers")
    now = datetime.now(timezone.utc)
    record = {
        "type": "replace_cart_item",
        "old_dish_id": str(action["old_dish_id"]),
        "new_dish_id": str(action["new_dish_id"]),
        "restaurant_id": str(action["restaurant_id"]),
        "cart_snapshot": dict(CARTS.get(token, {})),
        "constraints": dict(action.get("constraints") or {}),
        "status": "awaiting_confirmation",
        "created_at": now.isoformat(),
        "expires_at": (now + timedelta(minutes=5)).isoformat(),
    }
    PENDING_ACTIONS[token] = record
    _save_record("pending_action", token, record)
    return dict(record)


def get_pending_action(token: str) -> dict | None:
    """Return only this user's unexpired pending cart action."""
    profile_for(token)
    record = PENDING_ACTIONS.get(token)
    if not record:
        return None
    expires = datetime.fromisoformat(record["expires_at"])
    if expires <= datetime.now(timezone.utc) or record.get("status") != "awaiting_confirmation":
        clear_pending_action(token)
        return None
    return dict(record)


def clear_pending_action(token: str) -> None:
    """Cancel a pending action without changing the cart."""
    profile_for(token)
    PENDING_ACTIONS.pop(token, None)
    if not _db_url():
        return
    with _db_connect() as conn:
        _ensure_db(conn)
        conn.execute(
            "DELETE FROM twiggy_state WHERE kind='pending_action' AND record_key=%s",
            (token,),
        )


def claim_pending_action(token: str) -> dict | None:
    """Atomically claim a pending action so one confirmation cannot execute twice."""
    record = get_pending_action(token)
    if not record:
        return None
    if not _db_url():
        current = PENDING_ACTIONS.get(token)
        if not current or current.get("status") != "awaiting_confirmation":
            return None
        current["status"] = "executing"
        _save_record("pending_action", token, current)
        return dict(current)
    with _db_connect() as conn:
        _ensure_db(conn)
        row = conn.execute(
            """UPDATE twiggy_state
               SET payload = jsonb_set(payload, '{status}', '"executing"'::jsonb),
                   updated_at = NOW()
               WHERE kind='pending_action' AND record_key=%s
                 AND payload->>'status'='awaiting_confirmation'
                 AND (payload->>'expires_at')::timestamptz > NOW()
               RETURNING payload::text""",
            (token,),
        ).fetchone()
    if not row:
        PENDING_ACTIONS.pop(token, None)
        return None
    claimed = json.loads(row[0])
    PENDING_ACTIONS[token] = claimed
    return claimed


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
                            max_eta: int | None, min_spice_level: int | None) -> None:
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
    if min_spice_level is not None:
        if isinstance(min_spice_level, bool) or not 1 <= min_spice_level <= 5:
            raise CommerceError("min_spice_level must be between 1 and 5")


def search_restaurants(token: str, cuisine: str | None = None, veg_only: bool = False,
                       max_price: float | None = None, min_rating: float | None = None,
                       max_eta: int | None = None,
                       min_spice_level: int | None = None) -> list[dict]:
    _validate_search_filters(max_price, min_rating, max_eta, min_spice_level)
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
                and allowed(d, p) and (not veg_only or d["veg_type"] == "veg")
                and (min_spice_level is None or d.get("spice_level", 1) >= min_spice_level)]
        if max_price is not None:
            menu = [d for d in menu if d["price"] <= max_price]
        if not menu:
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


def _validate_cart_for_checkout(token: str) -> dict:
    """Revalidate the live cart against current profile, budget, and restaurant state."""
    profile = profile_for(token)
    cart = view_cart(token)
    if cart["empty"]:
        raise CommerceError("Cart is empty")
    if cart["total"] > profile["budget"]:
        raise CommerceError(
            f"Cart total ₹{cart['total']} exceeds your budget of ₹{profile['budget']}"
        )
    for item in cart["items"]:
        restaurant = RESTAURANTS[item["restaurant_id"]]
        if not restaurant["is_open"]:
            raise CommerceError("A restaurant in the cart is closed and cannot accept orders")
        dish = DISHES[item["dish_id"]]
        if not allowed(dish, profile):
            raise CommerceError("A cart item no longer satisfies your dietary or allergen profile")
    return cart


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
    candidate = dict(cart)
    candidate[dish_id] = candidate.get(dish_id, 0) + quantity
    total = sum(DISHES[item_id]["price"] * count for item_id, count in candidate.items())
    if total > p["budget"]:
        raise CommerceError(f"Cart total ₹{total} exceeds your budget of ₹{p['budget']}")
    CARTS[token] = candidate
    _save_record("cart", token, candidate)
    return view_cart(token)



def set_cart_item_quantity(token: str, dish_id: str, quantity: int) -> dict:
    """Set a cart item's quantity; zero removes it."""
    profile = profile_for(token)
    if quantity < 0 or quantity > 50:
        raise CommerceError("Quantity must be between 0 and 50")
    cart = CARTS.setdefault(token, {})
    if dish_id not in cart:
        raise CommerceError("Dish is not in your cart")
    if quantity == 0:
        cart.pop(dish_id)
    else:
        dish = DISHES.get(dish_id)
        if not dish:
            raise CommerceError("Dish not found")
        restaurant = RESTAURANTS[dish["restaurant_id"]]
        if not restaurant["is_open"]:
            raise CommerceError("Restaurant is closed and cannot accept orders")
        if not allowed(dish, profile):
            raise CommerceError("Dish violates your dietary or allergen profile")
        candidate = dict(cart)
        candidate[dish_id] = quantity
        total = sum(DISHES[item_id]["price"] * count for item_id, count in candidate.items())
        if total > profile["budget"]:
            raise CommerceError(f"Cart total ₹{total} exceeds your budget of ₹{profile['budget']}")
        CARTS[token] = candidate
    _save_record("cart", token, CARTS[token])
    return view_cart(token)



def replace_cart_item(token: str, old_dish_id: str, new_dish_id: str) -> dict:
    """Atomically replace one cart item, preserving its quantity and all cart constraints."""
    profile = profile_for(token)
    cart = CARTS.setdefault(token, {})
    if old_dish_id not in cart:
        raise CommerceError("Dish to replace is not in your cart")
    replacement = DISHES.get(new_dish_id)
    if replacement is None:
        raise CommerceError("Replacement dish not found")
    restaurant = RESTAURANTS[replacement["restaurant_id"]]
    if not restaurant["is_open"]:
        raise CommerceError("Replacement restaurant is closed and cannot accept orders")
    if not allowed(replacement, profile):
        raise CommerceError("Replacement dish violates your dietary or allergen profile")

    quantity = cart[old_dish_id]
    candidate = dict(cart)
    candidate.pop(old_dish_id)
    candidate[new_dish_id] = candidate.get(new_dish_id, 0) + quantity
    total = sum(DISHES[item_id]["price"] * count for item_id, count in candidate.items())
    if total > profile["budget"]:
        raise CommerceError(f"Replacement would make cart total ₹{total}, exceeding your budget of ₹{profile['budget']}")

    CARTS[token] = candidate
    _save_record("cart", token, candidate)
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
    cart = _validate_cart_for_checkout(token)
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
    cart = _validate_cart_for_checkout(token)
    if cart["total"] > 2000 and not high_value_approval:
        raise CommerceError("Order exceeds ₹2,000. Ask for a second explicit approval and retry with high_value_approval=true")
    confirmation = CONFIRMATIONS[confirmation_id]
    confirmation["used"] = True
    _save_record("confirmation", confirmation_id, confirmation)
    oid = "TG-" + secrets.token_hex(4).upper()
    created_at = datetime.now(timezone.utc)
    order = {
        "order_id": oid, "token": token, "status": "PLACED",
        "cart": cart, "created_at": created_at.isoformat(),
        "status_history": [{"status": "PLACED", "at": created_at.isoformat()}],
    }
    ORDERS[oid] = order
    CARTS[token] = {}
    _save_record("order", oid, order)
    _save_record("cart", token, CARTS[token])
    return {"order_id": oid, "status": "PLACED", "total": cart["total"],
            "eta_minutes": cart["eta_minutes"]}


def simulate_order_progress(order: dict, now: datetime | None = None) -> dict:
    """Advance an order through its lifecycle using elapsed time since placement.

    The default simulator runs at two real seconds per estimated delivery minute.
    Set ORDER_SIMULATOR_SECONDS_PER_ETA_MINUTE to tune the demo speed.
    Tracking lazily advances and persists state, so no always-on worker is needed.
    """
    legacy_statuses = {
        "confirmed": "PLACED", "placed": "PLACED", "accepted": "ACCEPTED",
        "preparing": "PREPARING", "out_for_delivery": "OUT_FOR_DELIVERY",
        "delivered": "DELIVERED", "cancelled": "CANCELLED",
    }
    order["status"] = legacy_statuses.get(order["status"], order["status"])
    if order["status"] in ("DELIVERED", "CANCELLED"):
        return order
    created_at = datetime.fromisoformat(order["created_at"])
    now = now or datetime.now(timezone.utc)
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    elapsed = max(0.0, (now - created_at).total_seconds())
    eta_minutes = max(1, int(order.get("cart", {}).get("eta_minutes", 1)))
    try:
        seconds_per_minute = float(os.getenv("ORDER_SIMULATOR_SECONDS_PER_ETA_MINUTE", "2"))
    except ValueError:
        seconds_per_minute = 2.0
    if not math.isfinite(seconds_per_minute) or seconds_per_minute <= 0:
        seconds_per_minute = 2.0
    duration = max(4.0, eta_minutes * seconds_per_minute)
    milestones = [
        (0.10, "ACCEPTED"),
        (0.25, "PREPARING"),
        (0.50, "OUT_FOR_DELIVERY"),
        (1.00, "DELIVERED"),
    ]
    target = "PLACED"
    for fraction, status in milestones:
        if elapsed >= duration * fraction:
            target = status
    current = order["status"]
    order.setdefault("status_history", [{"status": current, "at": order["created_at"]}])
    statuses = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    if current not in statuses:
        return order
    current_index = statuses.index(current)
    target_index = statuses.index(target)
    if target_index > current_index:
        changed_at = now.isoformat()
        for status in statuses[current_index + 1:target_index + 1]:
            order["status_history"].append({"status": status, "at": changed_at})
        order["status"] = target
    return order


def track_order(token: str, order_id: str) -> dict:
    profile_for(token)
    order = ORDERS.get(order_id)
    if not order or order["token"] != token:
        raise CommerceError("Order not found")
    previous_status = order["status"]
    simulate_order_progress(order)
    if order["status"] != previous_status:
        _save_record("order", order_id, order)
    return {k: v for k, v in order.items() if k != "token"}


def list_orders(token: str) -> list[dict]:
    """Advance and return the authenticated user's orders, newest first."""
    profile_for(token)
    owned = []
    for order_id, order in ORDERS.items():
        if order.get("token") != token:
            continue
        previous_status = order["status"]
        simulate_order_progress(order)
        if order["status"] != previous_status:
            _save_record("order", order_id, order)
        owned.append({k: v for k, v in order.items() if k != "token"})
    return sorted(owned, key=lambda order: order.get("created_at", ""), reverse=True)



def get_order_preferences(token: str, restaurant_name: str | None = None,
                          limit: int = 5) -> dict:
    """Derive a user's usual dishes from their own non-cancelled order history."""
    profile_for(token)
    if not 1 <= limit <= 10:
        raise CommerceError("limit must be between 1 and 10")
    query = (restaurant_name or "").strip().casefold()
    totals: dict[tuple[str, str], dict] = {}
    eligible_orders = 0
    for order in ORDERS.values():
        if order.get("token") != token or order.get("status") == "CANCELLED":
            continue
        cart = order.get("cart") or {}
        items = cart.get("items") or []
        if not items:
            continue
        eligible_orders += 1
        ordered_at = order.get("created_at", "")
        for item in items:
            name = str(item.get("restaurant", ""))
            if query and query not in name.casefold():
                continue
            key = (str(item.get("restaurant_id", "")), str(item.get("dish_id", "")))
            record = totals.setdefault(key, {
                "restaurant_id": key[0], "restaurant": name,
                "dish_id": key[1], "dish": str(item.get("name", "")),
                "times_ordered": 0, "total_quantity": 0,
                "last_ordered_at": ordered_at,
                "unit_price": item.get("unit_price"),
            })
            record["times_ordered"] += 1
            record["total_quantity"] += int(item.get("quantity", 1))
            if ordered_at > record["last_ordered_at"]:
                record["last_ordered_at"] = ordered_at
    usuals = sorted(
        totals.values(),
        key=lambda item: (
            item["times_ordered"], item["total_quantity"],
            item["last_ordered_at"],
        ),
        reverse=True,
    )[:limit]
    return {
        "orders_considered": eligible_orders,
        "restaurant_filter": restaurant_name,
        "usuals": usuals,
        "message": (
            "These suggestions are derived only from this user's non-cancelled orders. "
            "Check the current menu and profile restrictions before recommending or adding a dish."
        ),
    }


def cancel_order(token: str, order_id: str) -> dict:
    profile_for(token)
    order = ORDERS.get(order_id)
    if not order or order["token"] != token:
        raise CommerceError("Order not found")
    simulate_order_progress(order)
    if order["status"] not in ("PLACED", "ACCEPTED"):
        raise CommerceError("Order cannot be cancelled after preparation begins; cancellation is allowed only while PLACED or ACCEPTED")
    order["status"] = "CANCELLED"
    order.setdefault("status_history", []).append({
        "status": "CANCELLED", "at": datetime.now(timezone.utc).isoformat()
    })
    _save_record("order", order_id, order)
    return {"order_id": order_id, "status": "CANCELLED"}
