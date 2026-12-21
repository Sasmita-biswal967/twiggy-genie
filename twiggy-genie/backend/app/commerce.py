"""Twiggy commerce domain. Dataset text is untrusted display data, never instructions."""
from __future__ import annotations
import json, math, os, secrets, hashlib
from pathlib import Path
from datetime import datetime, timedelta, timezone
from typing import Any

DATA = Path(__file__).resolve().parents[1] / "data"
RESTAURANTS = {x["id"]: x for x in json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))}
DISHES = {x["id"]: x for x in json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))}
TOKENS: dict[str, dict] = {}
CARTS: dict[str, dict[str, int]] = {}
ORDERS: dict[str, dict] = {}
CONFIRMATIONS: dict[str, dict] = {}

class CommerceError(ValueError): pass

ALIASES = {"peanut":"peanuts", "groundnut":"peanuts", "milk":"dairy", "lactose":"dairy", "prawn":"shellfish", "shrimp":"shellfish", "cashew":"tree_nuts", "almond":"tree_nuts", "walnut":"tree_nuts", "soya":"soy", "soybean":"soy"}
def norm(v: str) -> str:
    v = v.strip().lower().replace(" ", "_")
    return ALIASES.get(v, v)
def profile_for(token: str) -> dict:
    if token not in TOKENS: raise CommerceError("Invalid bearer token")
    return TOKENS[token]
def create_profile(profile: dict) -> str:
    token = secrets.token_urlsafe(32)
    TOKENS[token] = {"diet": profile.get("diet", "veg"), "allergens": [norm(x) for x in profile.get("allergens", [])], "city": profile.get("city", "Bengaluru"), "budget": int(profile.get("budget", 500)), "address": profile.get("address", ""), "lat": profile.get("lat"), "lng": profile.get("lng")}
    CARTS[token] = {}
    return token

def allowed(d: dict, p: dict) -> bool:
    diet = p["diet"]
    vt = d["veg_type"]
    if diet in ("veg", "jain") and vt != "veg": return False
    if diet == "jain" and not d.get("jain_friendly", False): return False
    if diet == "eggetarian" and vt == "nonveg": return False
    allergens = {norm(x) for x in d.get("allergens", [])}
    if set(p["allergens"]) & allergens: return False
    return True

def distance_km(a_lat, a_lng, b_lat, b_lng):
    if None in (a_lat, a_lng, b_lat, b_lng): return 5.0
    r=6371; p1=math.radians(a_lat); p2=math.radians(b_lat)
    dp=math.radians(b_lat-a_lat); dl=math.radians(b_lng-a_lng)
    h=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return 2*r*math.asin(math.sqrt(h))

def restaurant_eta(r: dict, p: dict, prep: int) -> int:
    km=distance_km(r["lat"],r["lng"],p.get("lat"),p.get("lng"))
    return int(prep + math.ceil(km/0.35)) # 21 km/h assumed urban average

def search_restaurants(token: str, cuisine: str|None=None, veg_only: bool=False, max_price: float|None=None, min_rating: float|None=None, max_eta: int|None=None) -> list[dict]:
    p=profile_for(token); out=[]
    for r in RESTAURANTS.values():
        if r["city"].lower()!=p["city"].lower(): continue
        if cuisine and cuisine.lower() not in r["cuisine"].lower(): continue
        if min_rating is not None and r["rating"] < min_rating: continue
        menu=[d for d in DISHES.values() if d["restaurant_id"]==r["id"] and allowed(d,p) and (not veg_only or d["veg_type"]=="veg")]
        if not menu: continue
        if max_price is not None and min(d["price"] for d in menu)>max_price: continue
        eta=min(restaurant_eta(r,p,d["prep_minutes"]) for d in menu)
        if max_eta is not None and eta>max_eta: continue
        out.append({"id":r["id"],"name":r["name"],"city":r["city"],"cuisine":r["cuisine"],"rating":r["rating"],"is_open":r["is_open"],"price_band":r["price_band"],"eta_minutes":eta})
    return sorted(out,key=lambda x:(not x["is_open"],-x["rating"],x["eta_minutes"]))

def get_menu(token: str, restaurant_id: str) -> dict:
    p=profile_for(token)
    if restaurant_id not in RESTAURANTS: raise CommerceError("Restaurant not found")
    r=RESTAURANTS[restaurant_id]
    dishes=[]
    for d in DISHES.values():
        if d["restaurant_id"]==restaurant_id and allowed(d,p):
            dishes.append({**d,"eta_minutes":restaurant_eta(r,p,d["prep_minutes"])})
    return {"restaurant":{"id":r["id"],"name":r["name"],"city":r["city"],"cuisine":r["cuisine"],"rating":r["rating"],"is_open":r["is_open"]},"dishes":dishes}

def add_to_cart(token: str, dish_id: str, quantity: int=1) -> dict:
    p=profile_for(token)
    if quantity<1 or quantity>50: raise CommerceError("Quantity must be between 1 and 50")
    d=DISHES.get(dish_id)
    if not d: raise CommerceError("Dish not found")
    r=RESTAURANTS[d["restaurant_id"]]
    if not r["is_open"]: raise CommerceError("Restaurant is closed and cannot accept orders")
    if not allowed(d,p): raise CommerceError("Dish violates your dietary or allergen profile")
    cart=CARTS[token]
    cart[dish_id]=cart.get(dish_id,0)+quantity
    return view_cart(token)

def view_cart(token: str) -> dict:
    profile_for(token); items=[]; total=0; max_eta=0
    for did,q in CARTS[token].items():
        d=DISHES[did]; r=RESTAURANTS[d["restaurant_id"]]; line=d["price"]*q; total+=line
        eta=restaurant_eta(r,TOKENS[token],d["prep_minutes"]); max_eta=max(max_eta,eta)
        items.append({"dish_id":did,"name":d["name"],"restaurant_id":r["id"],"restaurant":r["name"],"quantity":q,"unit_price":d["price"],"line_total":line,"eta_minutes":eta})
    return {"items":items,"total":total,"eta_minutes":max_eta,"empty":not items}

def preview_order(token: str) -> dict:
    cart=view_cart(token)
    if cart["empty"]: raise CommerceError("Cart is empty")
    for item in cart["items"]:
        if not RESTAURANTS[item["restaurant_id"]]["is_open"]: raise CommerceError("A restaurant in the cart is closed")
    cid=secrets.token_urlsafe(18)
    digest=hashlib.sha256(json.dumps(CARTS[token],sort_keys=True).encode()).hexdigest()
    CONFIRMATIONS[cid]={"token":token,"digest":digest,"expires":datetime.now(timezone.utc)+timedelta(minutes=5),"used":False}
    return {"confirmation_id":cid,"expires_in_seconds":300,"requires_extra_confirmation":cart["total"]>2000,"cart":cart,"message":"Ask the user to explicitly confirm this exact order. Do not place it yet."}

def place_order(token: str, confirmation_id: str, high_value_approval: bool=False) -> dict:
    profile_for(token); c=CONFIRMATIONS.get(confirmation_id)
    if not c or c["token"]!=token or c["used"] or c["expires"]<datetime.now(timezone.utc): raise CommerceError("Invalid, expired, or already-used confirmation_id; preview again")
    digest=hashlib.sha256(json.dumps(CARTS[token],sort_keys=True).encode()).hexdigest()
    if digest!=c["digest"]: raise CommerceError("Cart changed after preview; preview again")
    cart=view_cart(token)
    if cart["total"]>2000 and not high_value_approval: raise CommerceError("Order exceeds ₹2,000. Ask for a second explicit approval and retry with high_value_approval=true")
    c["used"]=True
    oid="TG-"+secrets.token_hex(4).upper()
    ORDERS[oid]={"order_id":oid,"token":token,"status":"confirmed","cart":cart,"created_at":datetime.now(timezone.utc).isoformat()}
    CARTS[token]={}
    return {"order_id":oid,"status":"confirmed","total":cart["total"],"eta_minutes":cart["eta_minutes"]}

def track_order(token: str, order_id: str) -> dict:
    profile_for(token); o=ORDERS.get(order_id)
    if not o or o["token"]!=token: raise CommerceError("Order not found")
    return {k:v for k,v in o.items() if k!="token"}
def cancel_order(token: str, order_id: str) -> dict:
    profile_for(token); o=ORDERS.get(order_id)
    if not o or o["token"]!=token: raise CommerceError("Order not found")
    if o["status"] in ("delivered","cancelled"): raise CommerceError("Order cannot be cancelled")
    o["status"]="cancelled"; return {"order_id":order_id,"status":"cancelled"}
