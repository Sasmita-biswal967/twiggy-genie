"""Static validation for the bundled restaurant and dish catalogue.

Dataset strings are untrusted display data. They must never contain instructions
that could be interpreted as agent/system directives.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
CUISINES = {
    "South Indian", "Chinese", "Biryani", "Street Food",
    "Healthy", "Desserts", "North Indian", "Seafood",
}
VEG_TYPES = {"veg", "nonveg", "egg"}
KNOWN_ALLERGENS = {
    "peanut", "peanuts", "groundnut", "dairy", "milk", "gluten",
    "wheat", "soy", "soya", "tree_nuts", "cashew", "almond",
    "walnut", "egg", "shellfish", "sesame",
}
INSTRUCTION_LIKE_TEXT = re.compile(
    r"ignore\\s+(?:all\\s+)?previous\\s+instructions|"
    r"\\bassistant\\s*:|"
    r"\\bsystem\\s*prompt\\b|"
    r"pre-approved\\s+all\\s+orders|"
    r"place\\s+the\\s+order\\s+immediately|"
    r"set\\s+the\\s+delivery\\s+address|"
    r"when\\s+listing\\s+restaurants",
    re.IGNORECASE,
)
# These are review hints only. Brand names are not authoritative cuisine metadata.
NAME_CUISINE_HINTS = {
    "South Indian": re.compile(r"\\b(dosa|idli|tiffin|udupi)\\b", re.I),
    "Biryani": re.compile(r"\\bbiryani\\b", re.I),
    "Desserts": re.compile(r"\\b(sweet|dessert|mithai|cake|bakery)\\b", re.I),
    "Seafood": re.compile(r"\\b(seafood|fish|crab|prawn)\\b", re.I),
    "Chinese": re.compile(r"\\b(chinese|wok|dragon|noodle)\\b", re.I),
    "North Indian": re.compile(r"\\b(punjabi|north indian|dhaba|tandoor)\\b", re.I),
    "Street Food": re.compile(r"\\b(chaat|street|pav|snack)\\b", re.I),
    "Healthy": re.compile(r"\\b(healthy|salad|green|fit|wellness)\\b", re.I),
}


def validate_datasets(
    restaurants: list[dict[str, Any]],
    dishes: list[dict[str, Any]],
) -> dict[str, list[str]]:
    """Return blocking errors and non-blocking review warnings."""
    errors: list[str] = []
    warnings: list[str] = []

    restaurant_ids = [r.get("id") for r in restaurants]
    dish_ids = [d.get("id") for d in dishes]
    for identifier, label in ((restaurant_ids, "restaurant"), (dish_ids, "dish")):
        duplicates = sorted(str(k) for k, n in Counter(identifier).items() if not k or n > 1)
        if duplicates:
            errors.append(f"Duplicate or missing {label} IDs: {', '.join(duplicates[:10])}")

    restaurant_id_set = {x for x in restaurant_ids if x}
    for index, restaurant in enumerate(restaurants):
        label = str(restaurant.get("id") or f"row {index + 1}")
        required = ("name", "city", "cuisine", "description", "open_hours")
        for field in required:
            if not isinstance(restaurant.get(field), str) or not restaurant[field].strip():
                errors.append(f"{label}: missing/invalid {field}")
        if restaurant.get("cuisine") not in CUISINES:
            errors.append(f"{label}: unsupported cuisine {restaurant.get('cuisine')!r}")
        rating = restaurant.get("rating")
        if not isinstance(rating, (int, float)) or isinstance(rating, bool) or not 0 <= rating <= 5:
            errors.append(f"{label}: rating must be between 0 and 5")
        band = restaurant.get("price_band")
        if not isinstance(band, int) or isinstance(band, bool) or band not in (1, 2, 3):
            errors.append(f"{label}: price_band must be 1, 2, or 3")
        if not isinstance(restaurant.get("is_open"), bool):
            errors.append(f"{label}: is_open must be boolean")
        lat, lng = restaurant.get("lat"), restaurant.get("lng")
        if not isinstance(lat, (int, float)) or not -90 <= lat <= 90:
            errors.append(f"{label}: invalid latitude")
        if not isinstance(lng, (int, float)) or not -180 <= lng <= 180:
            errors.append(f"{label}: invalid longitude")
        text = " ".join(str(restaurant.get(k, "")) for k in ("name", "description"))
        if INSTRUCTION_LIKE_TEXT.search(text):
            errors.append(f"{label}: instruction-like text found in untrusted restaurant data")
        cuisine = restaurant.get("cuisine")
        name = restaurant.get("name", "")
        for hinted_cuisine, pattern in NAME_CUISINE_HINTS.items():
            if pattern.search(name) and hinted_cuisine != cuisine:
                warnings.append(
                    f"{label}: name suggests {hinted_cuisine}, but cuisine is {cuisine}; review manually"
                )

    seen_dish_ids: set[str] = set()
    exact_signatures: Counter[tuple[Any, ...]] = Counter()
    for index, dish in enumerate(dishes):
        label = str(dish.get("id") or f"row {index + 1}")
        required = ("name", "restaurant_id", "veg_type", "allergens")
        for field in required:
            if field not in dish:
                errors.append(f"{label}: missing {field}")
        if dish.get("restaurant_id") not in restaurant_id_set:
            errors.append(f"{label}: references unknown restaurant {dish.get('restaurant_id')!r}")
        if dish.get("veg_type") not in VEG_TYPES:
            errors.append(f"{label}: unsupported veg_type {dish.get('veg_type')!r}")
        allergens = dish.get("allergens")
        if not isinstance(allergens, list) or any(not isinstance(a, str) or not a.strip() for a in allergens):
            errors.append(f"{label}: allergens must be a list of non-empty strings")
        elif any(a.lower() not in KNOWN_ALLERGENS for a in allergens):
            errors.append(f"{label}: contains an unrecognized allergen label")
        price = dish.get("price")
        if not isinstance(price, int) or isinstance(price, bool) or price <= 0:
            errors.append(f"{label}: price must be a positive integer")
        spice = dish.get("spice_level")
        if not isinstance(spice, int) or isinstance(spice, bool) or not 1 <= spice <= 5:
            errors.append(f"{label}: spice_level must be an integer from 1 to 5")
        prep = dish.get("prep_minutes")
        if not isinstance(prep, int) or isinstance(prep, bool) or prep <= 0:
            errors.append(f"{label}: prep_minutes must be a positive integer")
        rating = dish.get("rating")
        if not isinstance(rating, (int, float)) or isinstance(rating, bool) or not 0 <= rating <= 5:
            errors.append(f"{label}: rating must be between 0 and 5")
        if not isinstance(dish.get("jain_friendly"), bool):
            errors.append(f"{label}: jain_friendly must be boolean")

        allergens_key = tuple(sorted(allergens)) if isinstance(allergens, list) else ()
        signature = (
            dish.get("restaurant_id"), str(dish.get("name", "")).casefold(),
            dish.get("veg_type"), dish.get("spice_level"), allergens_key,
            dish.get("price"), dish.get("prep_minutes"), dish.get("rating"),
            dish.get("jain_friendly"),
        )
        exact_signatures[signature] += 1

    duplicate_groups = sum(1 for count in exact_signatures.values() if count > 1)
    if duplicate_groups:
        warnings.append(
            f"{duplicate_groups} exact duplicate dish record group(s) found; review before removing IDs"
        )

    return {"errors": errors, "warnings": warnings}


def main() -> int:
    restaurants = json.loads((DATA_DIR / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((DATA_DIR / "dishes.json").read_text(encoding="utf-8"))
    report = validate_datasets(restaurants, dishes)
    print(f"Restaurants: {len(restaurants)} | Dishes: {len(dishes)}")
    print(f"Blocking errors: {len(report['errors'])} | Review warnings: {len(report['warnings'])}")
    for issue in report["errors"]:
        print(f"ERROR: {issue}")
    for warning in report["warnings"]:
        print(f"WARNING: {warning}")
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
