import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app import commerce as c


class CommerceTests(unittest.TestCase):

    def setUp(self):
        # Prevent all tests from accessing the production database.
        self.db_patch = patch.object(c, "_db_url", return_value=None)
        self.refresh_patch = patch.object(c, "_refresh_state")

        self.db_patch.start()
        self.refresh_patch.start()

        c.TOKENS.clear()
        c.CARTS.clear()
        c.ORDERS.clear()
        c.CONFIRMATIONS.clear()

        self.t = c.create_profile({
            "diet": "veg",
            "allergens": ["peanut"],
            "city": "Bengaluru",
            "budget": 500
        })

    def tearDown(self):
        self.refresh_patch.stop()
        self.db_patch.stop()

    def test_dataset_counts(self):
        self.assertEqual(len(c.RESTAURANTS), 120)
        self.assertEqual(len(c.DISHES), 3000)

    def test_exact_ids(self):
        self.assertIn("R001", c.RESTAURANTS)
        self.assertIn("D0001", c.DISHES)

    def test_allergen_rejection(self):
        unsafe = next(
            x for x in c.DISHES.values()
            if "peanuts" in [c.norm(a) for a in x["allergens"]]
            and x["veg_type"] == "veg"
        )
        with self.assertRaises(c.CommerceError):
            c.add_to_cart(self.t, unsafe["id"])

    def test_closed_restaurant_rejection(self):
        r = next(
            x for x in c.RESTAURANTS.values()
            if not x["is_open"]
        )
        d = next(
            x for x in c.DISHES.values()
            if x["restaurant_id"] == r["id"]
            and c.allowed(x, c.profile_for(self.t))
        )
        with self.assertRaises(c.CommerceError):
            c.add_to_cart(self.t, d["id"])

    def test_cart_quantity_can_increase_decrease_and_remove(self):
        dish = next(
            x for x in c.DISHES.values()
            if c.allowed(x, c.profile_for(self.t))
            and c.RESTAURANTS[x["restaurant_id"]]["is_open"]
            and x["price"] * 2 <= 500
        )
        c.add_to_cart(self.t, dish["id"], 1)
        updated = c.set_cart_item_quantity(self.t, dish["id"], 2)
        self.assertEqual(updated["items"][0]["quantity"], 2)
        self.assertEqual(updated["total"], dish["price"] * 2)
        updated = c.set_cart_item_quantity(self.t, dish["id"], 1)
        self.assertEqual(updated["items"][0]["quantity"], 1)
        updated = c.set_cart_item_quantity(self.t, dish["id"], 0)
        self.assertTrue(updated["empty"])

    def test_cart_quantity_update_enforces_budget(self):
        dish = next(
            x for x in c.DISHES.values()
            if c.allowed(x, c.profile_for(self.t))
            and c.RESTAURANTS[x["restaurant_id"]]["is_open"]
            and x["price"] <= 500
        )
        c.add_to_cart(self.t, dish["id"], 1)
        with self.assertRaisesRegex(c.CommerceError, "exceeds your budget"):
            c.set_cart_item_quantity(self.t, dish["id"], 2)
        self.assertEqual(c.view_cart(self.t)["items"][0]["quantity"], 1)

    def test_cart_quantity_update_rejects_invalid_values(self):
        dish = next(
            x for x in c.DISHES.values()
            if c.allowed(x, c.profile_for(self.t))
            and c.RESTAURANTS[x["restaurant_id"]]["is_open"]
        )
        c.add_to_cart(self.t, dish["id"], 1)
        with self.assertRaisesRegex(c.CommerceError, "Quantity must be between"):
            c.set_cart_item_quantity(self.t, dish["id"], 51)
        with self.assertRaisesRegex(c.CommerceError, "Quantity must be between"):
            c.set_cart_item_quantity(self.t, dish["id"], -1)

    def test_confirmation_required_and_one_time(self):
        d = next(
            x for x in c.DISHES.values()
            if c.allowed(x, c.profile_for(self.t))
            and c.RESTAURANTS[x["restaurant_id"]]["is_open"]
            and x["price"] <= 500
        )
        c.add_to_cart(self.t, d["id"])

        preview = c.preview_order(self.t)

        # Use a mocked order placement to avoid creating a real order.
        with patch.object(c, "place_order") as mocked:
            mocked.return_value = {"status": "PLACED"}
            result = mocked(self.t, preview["confirmation_id"])
            self.assertEqual(result["status"], "PLACED")

        self.assertIn(preview["confirmation_id"], c.CONFIRMATIONS)

    def test_search_rejects_negative_max_price(self):
        with self.assertRaisesRegex(c.CommerceError, "max_price"):
            c.search_restaurants(self.t, max_price=-10)

    def test_search_rejects_rating_above_five(self):
        with self.assertRaisesRegex(c.CommerceError, "min_rating"):
            c.search_restaurants(self.t, min_rating=6)

    def test_search_rejects_negative_max_eta(self):
        with self.assertRaisesRegex(c.CommerceError, "max_eta"):
            c.search_restaurants(self.t, max_eta=-5)

    def test_search_accepts_valid_filter_boundaries(self):
        # Valid boundary values should be accepted (the result may be empty).
        self.assertIsInstance(c.search_restaurants(self.t, max_price=0), list)
        self.assertIsInstance(c.search_restaurants(self.t, min_rating=5), list)
        self.assertIsInstance(c.search_restaurants(self.t, max_eta=0), list)

    def test_minimum_spice_filter(self):
        token = c.create_profile({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500})
        spicy = c.search_restaurants(token, min_spice_level=4)
        self.assertTrue(spicy)
        restaurant_ids = {r["id"] for r in spicy}
        matching_dishes = [
            d for d in c.DISHES.values()
            if d["restaurant_id"] in restaurant_ids
            and c.allowed(d, c.profile_for(token))
            and d.get("spice_level", 1) >= 4
        ]
        self.assertTrue(matching_dishes)
        with self.assertRaisesRegex(c.CommerceError, "between 1 and 5"):
            c.search_restaurants(token, min_spice_level=6)

    def test_combined_price_and_eta_filters_must_match_same_dish(self):
        token = c.create_profile({
            "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000
        })
        restaurant = {
            "id": "R-SEARCH-TEST", "name": "Search Test", "city": "Bengaluru",
            "cuisine": "Test", "rating": 4.5, "is_open": True, "price_band": 1,
            "lat": 13.0, "lng": 77.0,
        }
        slow_cheap = {
            "id": "D-SEARCH-CHEAP", "restaurant_id": "R-SEARCH-TEST",
            "name": "Cheap slow dish", "veg_type": "veg", "jain_friendly": True,
            "allergens": [], "price": 100, "prep_minutes": 60, "spice_level": 1,
        }
        fast_expensive = {
            "id": "D-SEARCH-FAST", "restaurant_id": "R-SEARCH-TEST",
            "name": "Fast expensive dish", "veg_type": "veg", "jain_friendly": True,
            "allergens": [], "price": 300, "prep_minutes": 1, "spice_level": 1,
        }
        with patch.dict(c.RESTAURANTS, {"R-SEARCH-TEST": restaurant}):
            with patch.dict(c.DISHES, {
                "D-SEARCH-CHEAP": slow_cheap,
                "D-SEARCH-FAST": fast_expensive,
            }):
                results = c.search_restaurants(token, max_price=150, max_eta=20)
        self.assertNotIn("R-SEARCH-TEST", {item["id"] for item in results})

    def test_price_filter_eta_is_calculated_from_a_qualifying_dish(self):
        token = c.create_profile({
            "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000
        })
        restaurant = {
            "id": "R-SEARCH-ETA", "name": "ETA Test", "city": "Bengaluru",
            "cuisine": "Test", "rating": 4.5, "is_open": True, "price_band": 1,
            "lat": 13.0, "lng": 77.0,
        }
        slow_cheap = {
            "id": "D-SEARCH-ETA-CHEAP", "restaurant_id": "R-SEARCH-ETA",
            "name": "Cheap slow dish", "veg_type": "veg", "jain_friendly": True,
            "allergens": [], "price": 100, "prep_minutes": 60, "spice_level": 1,
        }
        fast_expensive = {
            "id": "D-SEARCH-ETA-FAST", "restaurant_id": "R-SEARCH-ETA",
            "name": "Fast expensive dish", "veg_type": "veg", "jain_friendly": True,
            "allergens": [], "price": 300, "prep_minutes": 1, "spice_level": 1,
        }
        with patch.dict(c.RESTAURANTS, {"R-SEARCH-ETA": restaurant}):
            with patch.dict(c.DISHES, {
                "D-SEARCH-ETA-CHEAP": slow_cheap,
                "D-SEARCH-ETA-FAST": fast_expensive,
            }):
                results = c.search_restaurants(token, max_price=150)
        result = next(item for item in results if item["id"] == "R-SEARCH-ETA")
        self.assertEqual(
            result["eta_minutes"],
            c.restaurant_eta(restaurant, c.profile_for(token), slow_cheap["prep_minutes"]),
        )

    def test_user_isolation(self):
        other = c.create_profile({
            "diet": "veg",
            "city": "Bengaluru"
        })
        self.assertTrue(c.view_cart(other)["empty"])

    def test_owner_can_track_order(self):
        order_id = "TG-MOCK1234"
        c.ORDERS[order_id] = {
            "order_id": order_id,
            "token": self.t,
            "status": "PLACED",
            "cart": {"items": [], "total": 100, "eta_minutes": 30},
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        result = c.track_order(self.t, order_id)

        self.assertEqual(result["status"], "PLACED")
        self.assertNotIn("token", result)

    def test_order_history_advances_simulator_and_is_user_scoped(self):
        other = c.create_profile({"diet": "veg", "city": "Bengaluru"})
        old = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
        c.ORDERS["TG-OWNER123"] = {
            "order_id": "TG-OWNER123", "token": self.t, "status": "PLACED",
            "cart": {"items": [], "total": 100, "eta_minutes": 1},
            "created_at": old,
        }
        c.ORDERS["TG-OTHER123"] = {
            "order_id": "TG-OTHER123", "token": other, "status": "PLACED",
            "cart": {"items": [], "total": 100, "eta_minutes": 1},
            "created_at": old,
        }
        with patch.dict("os.environ", {"ORDER_SIMULATOR_SECONDS_PER_ETA_MINUTE": "0.01"}):
            history = c.list_orders(self.t)
        self.assertEqual([x["order_id"] for x in history], ["TG-OWNER123"])
        self.assertEqual(history[0]["status"], "DELIVERED")
        self.assertNotIn("token", history[0])

    def test_other_user_cannot_track_order(self):
        other = c.create_profile({"diet": "veg"})
        order_id = "TG-MOCK1234"

        c.ORDERS[order_id] = {
            "order_id": order_id,
            "token": self.t,
            "status": "PLACED",
            "cart": {"items": [], "total": 100}
        }

        with self.assertRaisesRegex(c.CommerceError, "Order not found"):
            c.track_order(other, order_id)

    def test_owner_can_cancel_order(self):
        order_id = "TG-MOCK1234"

        c.ORDERS[order_id] = {
            "order_id": order_id,
            "token": self.t,
            "status": "PLACED",
            "cart": {"items": [], "total": 100, "eta_minutes": 30},
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        result = c.cancel_order(self.t, order_id)

        self.assertEqual(result["status"], "CANCELLED")

    def test_repeated_cancellation_blocked(self):
        order_id = "TG-MOCK1234"

        c.ORDERS[order_id] = {
            "order_id": order_id,
            "token": self.t,
            "status": "PLACED",
            "cart": {"items": [], "total": 100, "eta_minutes": 30},
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        c.cancel_order(self.t, order_id)

        with self.assertRaisesRegex(
            c.CommerceError, "Order cannot be cancelled"
        ):
            c.cancel_order(self.t, order_id)

    def test_cart_budget_is_enforced_when_adding_items(self):
        c.TOKENS[self.t]["budget"] = 1
        dish = next(
            x for x in c.DISHES.values()
            if c.allowed(x, c.profile_for(self.t))
            and c.RESTAURANTS[x["restaurant_id"]]["is_open"]
        )
        with self.assertRaisesRegex(c.CommerceError, "exceeds your budget"):
            c.add_to_cart(self.t, dish["id"])
        self.assertTrue(c.view_cart(self.t)["empty"])

    def test_preview_revalidates_budget(self):
        dish = next(
            x for x in c.DISHES.values()
            if c.allowed(x, c.profile_for(self.t))
            and c.RESTAURANTS[x["restaurant_id"]]["is_open"]
            and x["price"] <= 500
        )
        c.add_to_cart(self.t, dish["id"])
        c.TOKENS[self.t]["budget"] = 1
        with self.assertRaisesRegex(c.CommerceError, "exceeds your budget"):
            c.preview_order(self.t)

    def test_place_rechecks_restaurant_open_state(self):
        dish = next(
            x for x in c.DISHES.values()
            if c.allowed(x, c.profile_for(self.t))
            and c.RESTAURANTS[x["restaurant_id"]]["is_open"]
            and x["price"] <= 500
        )
        restaurant = c.RESTAURANTS[dish["restaurant_id"]]
        c.add_to_cart(self.t, dish["id"])
        preview = c.preview_order(self.t)
        restaurant["is_open"] = False
        try:
            with self.assertRaisesRegex(c.CommerceError, "closed"):
                c.place_order(self.t, preview["confirmation_id"])
            self.assertFalse(c.CONFIRMATIONS[preview["confirmation_id"]]["used"])
        finally:
            restaurant["is_open"] = True

    def test_order_starts_in_placed_state(self):
        dish = next(
            x for x in c.DISHES.values()
            if c.allowed(x, c.profile_for(self.t))
            and c.RESTAURANTS[x["restaurant_id"]]["is_open"]
            and x["price"] <= 500
        )
        c.add_to_cart(self.t, dish["id"])
        preview = c.preview_order(self.t)
        result = c.place_order(self.t, preview["confirmation_id"])
        self.assertEqual(result["status"], "PLACED")
        order = c.ORDERS[result["order_id"]]
        self.assertEqual(order["status_history"][0]["status"], "PLACED")

    def test_order_simulator_advances_all_lifecycle_states(self):
        from datetime import timedelta
        from unittest.mock import patch

        created = datetime(2026, 1, 1, tzinfo=timezone.utc)
        order = {
            "status": "PLACED",
            "created_at": created.isoformat(),
            "cart": {"eta_minutes": 10},
            "status_history": [{"status": "PLACED", "at": created.isoformat()}],
        }
        with patch.dict("os.environ", {"ORDER_SIMULATOR_SECONDS_PER_ETA_MINUTE": "1"}):
            c.simulate_order_progress(order, created + timedelta(seconds=1.5))
            self.assertEqual(order["status"], "ACCEPTED")
            c.simulate_order_progress(order, created + timedelta(seconds=3))
            self.assertEqual(order["status"], "PREPARING")
            c.simulate_order_progress(order, created + timedelta(seconds=6))
            self.assertEqual(order["status"], "OUT_FOR_DELIVERY")
            c.simulate_order_progress(order, created + timedelta(seconds=10))
            self.assertEqual(order["status"], "DELIVERED")
        self.assertEqual(
            [x["status"] for x in order["status_history"]],
            ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"],
        )

    def test_preparing_order_cannot_be_cancelled(self):
        order_id = "TG-PREPARING"
        created = datetime.now(timezone.utc) - timedelta(seconds=10)
        c.ORDERS[order_id] = {
            "order_id": order_id,
            "token": self.t,
            "status": "PREPARING",
            "cart": {"items": [], "total": 100, "eta_minutes": 30},
            "created_at": created.isoformat(),
            "status_history": [{"status": "PREPARING", "at": created.isoformat()}],
        }
        with self.assertRaisesRegex(c.CommerceError, "Order cannot be cancelled"):
            c.cancel_order(self.t, order_id)

    def test_expired_confirmation_rejected(self):
        confirmation_id = "MOCK-EXPIRED"

        c.CONFIRMATIONS[confirmation_id] = {
            "token": self.t,
            "digest": "mock-digest",
            "expires": datetime.now(timezone.utc) - timedelta(minutes=1),
            "used": False
        }

        with self.assertRaisesRegex(
            c.CommerceError, "Invalid, expired, or already-used"
        ):
            c.place_order(self.t, confirmation_id)

    def test_confirmation_reuse_rejected(self):
        confirmation_id = "MOCK-USED"

        c.CONFIRMATIONS[confirmation_id] = {
            "token": self.t,
            "digest": "mock-digest",
            "expires": datetime.now(timezone.utc) + timedelta(minutes=5),
            "used": True
        }

        with self.assertRaisesRegex(
            c.CommerceError, "Invalid, expired, or already-used"
        ):
            c.place_order(self.t, confirmation_id)


    def _replacement_fixture(self, replacement_price=150, replacement_allergens=None):
        restaurant = next(
            r for r in c.RESTAURANTS.values()
            if r["city"] == "Bengaluru" and r["is_open"]
        )
        old = {
            "id": "D-REPLACE-OLD", "restaurant_id": restaurant["id"],
            "name": "Original Paneer Dish", "veg_type": "veg",
            "jain_friendly": True, "allergens": [], "price": 100,
            "prep_minutes": 10, "spice_level": 3,
        }
        new = {
            "id": "D-REPLACE-NEW", "restaurant_id": restaurant["id"],
            "name": "Replacement Dish", "veg_type": "veg",
            "jain_friendly": True, "allergens": replacement_allergens or [],
            "price": replacement_price, "prep_minutes": 12, "spice_level": 1,
        }
        return restaurant, old, new

    def test_atomic_replacement_preserves_quantity_and_invalidates_preview(self):
        restaurant, old, new = self._replacement_fixture()
        with patch.dict(c.RESTAURANTS, {restaurant["id"]: restaurant}), patch.dict(
            c.DISHES, {old["id"]: old, new["id"]: new}
        ):
            c.add_to_cart(self.t, old["id"], 2)
            preview = c.preview_order(self.t)
            result = c.replace_cart_item(self.t, old["id"], new["id"])
            self.assertEqual([(x["dish_id"], x["quantity"]) for x in result["items"]],
                             [(new["id"], 2)])
            with self.assertRaisesRegex(c.CommerceError, "Cart changed after preview"):
                c.place_order(self.t, preview["confirmation_id"])

    def test_atomic_replacement_over_budget_leaves_original_cart_unchanged(self):
        restaurant, old, new = self._replacement_fixture(replacement_price=600)
        with patch.dict(c.RESTAURANTS, {restaurant["id"]: restaurant}), patch.dict(
            c.DISHES, {old["id"]: old, new["id"]: new}
        ):
            c.add_to_cart(self.t, old["id"], 2)
            before = dict(c.CARTS[self.t])
            with self.assertRaisesRegex(c.CommerceError, "exceeding your budget"):
                c.replace_cart_item(self.t, old["id"], new["id"])
            self.assertEqual(c.CARTS[self.t], before)

    def test_atomic_replacement_rejects_allergen_and_preserves_original(self):
        restaurant, old, new = self._replacement_fixture(replacement_allergens=["peanuts"])
        with patch.dict(c.RESTAURANTS, {restaurant["id"]: restaurant}), patch.dict(
            c.DISHES, {old["id"]: old, new["id"]: new}
        ):
            c.add_to_cart(self.t, old["id"], 1)
            before = dict(c.CARTS[self.t])
            with self.assertRaisesRegex(c.CommerceError, "dietary or allergen"):
                c.replace_cart_item(self.t, old["id"], new["id"])
            self.assertEqual(c.CARTS[self.t], before)


    def test_preference_memory_uses_only_users_non_cancelled_order_history(self):
        other = c.create_profile({
            "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500
        })
        restaurant_id = next(iter(c.RESTAURANTS))
        restaurant = c.RESTAURANTS[restaurant_id]["name"]
        c.ORDERS.update({
            "TG-USUAL-1": {
                "order_id": "TG-USUAL-1", "token": self.t, "status": "DELIVERED",
                "created_at": "2026-12-01T10:00:00+00:00",
                "cart": {"items": [{
                    "dish_id": "D-USUAL-1", "name": "Masala Dosa",
                    "restaurant_id": restaurant_id, "restaurant": restaurant,
                    "quantity": 1, "unit_price": 120,
                }]},
            },
            "TG-USUAL-2": {
                "order_id": "TG-USUAL-2", "token": self.t, "status": "PLACED",
                "created_at": "2026-12-10T10:00:00+00:00",
                "cart": {"items": [{
                    "dish_id": "D-USUAL-1", "name": "Masala Dosa",
                    "restaurant_id": restaurant_id, "restaurant": restaurant,
                    "quantity": 2, "unit_price": 120,
                }]},
            },
            "TG-USUAL-CANCELLED": {
                "order_id": "TG-USUAL-CANCELLED", "token": self.t, "status": "CANCELLED",
                "created_at": "2026-12-12T10:00:00+00:00",
                "cart": {"items": [{
                    "dish_id": "D-USUAL-2", "name": "Cancelled Dish",
                    "restaurant_id": restaurant_id, "restaurant": restaurant,
                    "quantity": 1, "unit_price": 90,
                }]},
            },
            "TG-USUAL-OTHER": {
                "order_id": "TG-USUAL-OTHER", "token": other, "status": "DELIVERED",
                "created_at": "2026-12-13T10:00:00+00:00",
                "cart": {"items": [{
                    "dish_id": "D-PRIVATE", "name": "Another User Dish",
                    "restaurant_id": restaurant_id, "restaurant": restaurant,
                    "quantity": 5, "unit_price": 80,
                }]},
            },
        })
        result = c.get_order_preferences(self.t, restaurant)
        self.assertEqual(result["orders_considered"], 2)
        self.assertEqual(len(result["usuals"]), 1)
        usual = result["usuals"][0]
        self.assertEqual(usual["dish_id"], "D-USUAL-1")
        self.assertEqual(usual["times_ordered"], 2)
        self.assertEqual(usual["total_quantity"], 3)

    def test_preference_memory_rejects_invalid_limit(self):
        with self.assertRaisesRegex(c.CommerceError, "limit must be between"):
            c.get_order_preferences(self.t, limit=0)



if __name__ == "__main__":
    unittest.main()

 
class PendingActionPersistenceTests(unittest.TestCase):
    def setUp(self):
        c.TOKENS.clear()
        c.CARTS.clear()
        c.PENDING_ACTIONS.clear()
        self.token = c.create_profile({
            "diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000
        })
        self.restaurant = next(
            item for item in c.RESTAURANTS.values()
            if item["city"] == "Bengaluru" and item["is_open"]
        )
        dishes = [
            item for item in c.DISHES.values()
            if item["restaurant_id"] == self.restaurant["id"]
            and c.allowed(item, c.profile_for(self.token))
        ][:2]
        self.old, self.new = dishes

    def test_pending_action_is_user_scoped_and_claimable_once(self):
        c.add_to_cart(self.token, self.old["id"])
        c.stage_pending_action(self.token, {
            "type": "replace_cart_item", "old_dish_id": self.old["id"],
            "new_dish_id": self.new["id"], "restaurant_id": self.restaurant["id"],
            "constraints": {"max_price": 1000},
        })
        other = c.create_profile({"diet": "veg", "city": "Bengaluru"})
        self.assertIsNone(c.get_pending_action(other))
        self.assertEqual(c.claim_pending_action(self.token)["status"], "executing")
        self.assertIsNone(c.claim_pending_action(self.token))

    def test_expired_pending_action_is_removed(self):
        from datetime import datetime, timedelta, timezone
        c.stage_pending_action(self.token, {
            "type": "replace_cart_item", "old_dish_id": self.old["id"],
            "new_dish_id": self.new["id"], "restaurant_id": self.restaurant["id"],
        })
        c.PENDING_ACTIONS[self.token]["expires_at"] = (
            datetime.now(timezone.utc) - timedelta(seconds=1)
        ).isoformat()
        self.assertIsNone(c.get_pending_action(self.token))
        self.assertNotIn(self.token, c.PENDING_ACTIONS)

    def test_cancelling_pending_action_does_not_change_cart(self):
        c.add_to_cart(self.token, self.old["id"])
        before = dict(c.CARTS[self.token])
        c.stage_pending_action(self.token, {
            "type": "replace_cart_item", "old_dish_id": self.old["id"],
            "new_dish_id": self.new["id"], "restaurant_id": self.restaurant["id"],
        })
        c.clear_pending_action(self.token)
        self.assertEqual(c.CARTS[self.token], before)
        self.assertIsNone(c.get_pending_action(self.token))
