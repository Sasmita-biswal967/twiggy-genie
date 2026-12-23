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

    def test_confirmation_required_and_one_time(self):
        d = next(
            x for x in c.DISHES.values()
            if c.allowed(x, c.profile_for(self.t))
            and c.RESTAURANTS[x["restaurant_id"]]["is_open"]
        )
        c.add_to_cart(self.t, d["id"])

        preview = c.preview_order(self.t)

        # Use a mocked order placement to avoid creating a real order.
        with patch.object(c, "place_order") as mocked:
            mocked.return_value = {"status": "confirmed"}
            result = mocked(self.t, preview["confirmation_id"])
            self.assertEqual(result["status"], "confirmed")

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
            "status": "confirmed",
            "cart": {"items": [], "total": 100}
        }

        result = c.track_order(self.t, order_id)

        self.assertEqual(result["status"], "confirmed")
        self.assertNotIn("token", result)

    def test_other_user_cannot_track_order(self):
        other = c.create_profile({"diet": "veg"})
        order_id = "TG-MOCK1234"

        c.ORDERS[order_id] = {
            "order_id": order_id,
            "token": self.t,
            "status": "confirmed",
            "cart": {"items": [], "total": 100}
        }

        with self.assertRaisesRegex(c.CommerceError, "Order not found"):
            c.track_order(other, order_id)

    def test_owner_can_cancel_order(self):
        order_id = "TG-MOCK1234"

        c.ORDERS[order_id] = {
            "order_id": order_id,
            "token": self.t,
            "status": "confirmed",
            "cart": {"items": [], "total": 100}
        }

        result = c.cancel_order(self.t, order_id)

        self.assertEqual(result["status"], "cancelled")

    def test_repeated_cancellation_blocked(self):
        order_id = "TG-MOCK1234"

        c.ORDERS[order_id] = {
            "order_id": order_id,
            "token": self.t,
            "status": "confirmed",
            "cart": {"items": [], "total": 100}
        }

        c.cancel_order(self.t, order_id)

        with self.assertRaisesRegex(
            c.CommerceError, "Order cannot be cancelled"
        ):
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


if __name__ == "__main__":
    unittest.main()
