import sys
import types as pytypes
import unittest
from unittest.mock import patch

from app import commerce as c
from app.agent import Chat, _requested_max_eta, _requested_max_price, _mutation_confirmation_clarification, _is_explicit_single_action_confirmation, chat


class FakePart:
    @staticmethod
    def from_function_response(name, response):
        return {"name": name, "response": response}


class FakeContent:
    def __init__(self, role, parts):
        self.role = role
        self.parts = parts


class FakeAutomaticFunctionCallingConfig:
    def __init__(self, disable):
        self.disable = disable


class FakeGenerateContentConfig:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.db_patch = patch.object(c, "_db_url", return_value=None)
        self.refresh_patch = patch.object(c, "_refresh_state")
        self.db_patch.start()
        self.refresh_patch.start()

        c.TOKENS.clear()
        c.CARTS.clear()
        c.ORDERS.clear()
        c.CONFIRMATIONS.clear()

        self.token = c.create_profile({
            "diet": "veg",
            "allergens": [],
            "city": "Mumbai",
            "budget": 1000,
        })

    def tearDown(self):
        self.refresh_patch.stop()
        self.db_patch.stop()

    def _run_mocked_agent(self, message, function_calls=None, final_text="Done.", history=None):
        first_response = pytypes.SimpleNamespace(
            function_calls=function_calls or [],
            candidates=[pytypes.SimpleNamespace(
                content=pytypes.SimpleNamespace(role="model", parts=[])
            )] if function_calls else [],
            text=None if function_calls else final_text,
        )
        final_response = pytypes.SimpleNamespace(
            function_calls=[], candidates=[], text=final_text,
        )
        responses = [first_response, final_response] if function_calls else [first_response]

        class FakeModels:
            def generate_content(self, **kwargs):
                return responses.pop(0)

        class FakeClient:
            def __init__(self, api_key):
                self.models = FakeModels()

        genai_module = pytypes.ModuleType("google.genai")
        genai_module.Client = FakeClient
        types_module = pytypes.ModuleType("google.genai.types")
        types_module.Part = FakePart
        types_module.Content = FakeContent
        types_module.AutomaticFunctionCallingConfig = FakeAutomaticFunctionCallingConfig
        types_module.GenerateContentConfig = FakeGenerateContentConfig
        genai_module.types = types_module
        google_module = pytypes.ModuleType("google")
        google_module.genai = genai_module

        with patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}), patch.dict(
            sys.modules,
            {"google": google_module, "google.genai": genai_module,
             "google.genai.types": types_module},
        ):
            return chat(
                Chat(message=message, history=history or []),
                authorization=f"Bearer {self.token}",
                idempotency_key=None,
            )

    def test_requested_delivery_eta_is_extracted_from_current_message(self):
        body = Chat(message="Order vegetarian food that arrives in 30 minutes.")
        self.assertEqual(_requested_max_eta(body), 30)

    def test_requested_delivery_eta_persists_from_user_history(self):
        body = Chat(
            message="Add the Kadai Paneer combo.",
            history=[
                {"role": "user", "content": "Find spicy vegetarian food delivered within 30 minutes."},
                {"role": "assistant", "content": "Here are some options."},
            ],
        )
        self.assertEqual(_requested_max_eta(body), 30)

    def test_requested_delivery_eta_uses_strictest_explicit_limit(self):
        body = Chat(
            message="Actually, make sure it arrives within 25 minutes.",
            history=[
                {"role": "user", "content": "I need delivery in 30 minutes."},
            ],
        )
        self.assertEqual(_requested_max_eta(body), 25)

    def test_user_can_explicitly_revise_delivery_eta(self):
        body = Chat(
            message="Actually, 45 minutes is acceptable.",
            history=[
                {"role": "user", "content": "I need delivery in 30 minutes."},
            ],
        )
        self.assertEqual(_requested_max_eta(body), 45)

    def test_requested_delivery_eta_is_none_when_not_specified(self):
        body = Chat(message="Add one Kadai Paneer combo.")
        self.assertIsNone(_requested_max_eta(body))

    def test_chat_idempotency_replays_completed_response(self):
        first = c.claim_chat_request(self.token, "retry-key-1", "request-hash")
        self.assertEqual(first["status"], "in_progress")

        saved = {"reply": "Added once.", "tool_trace": ["add_to_cart"], "agent_mode": "gemini"}
        c.complete_chat_request(self.token, "retry-key-1", "request-hash", saved)

        replay = c.claim_chat_request(self.token, "retry-key-1", "request-hash")
        self.assertEqual(replay["status"], "complete")
        self.assertEqual(replay["response"], saved)

    def test_chat_idempotency_rejects_key_reused_for_different_request(self):
        c.claim_chat_request(self.token, "retry-key-2", "original-hash")
        with self.assertRaisesRegex(
            c.CommerceError, "Idempotency-Key was already used"
        ):
            c.claim_chat_request(self.token, "retry-key-2", "different-hash")

    def test_chat_first_idempotency_key_executes_and_replays(self):
        body = Chat(message="Find spicy vegetarian food under 300.")
        headers = {"authorization": f"Bearer {self.token}"}
        with patch.dict("os.environ", {"GEMINI_API_KEY": "", "GOOGLE_API_KEY": ""}):
            first = chat(
                body,
                **headers,
                idempotency_key="first-chat-request-key",
            )
            replay = chat(
                body,
                **headers,
                idempotency_key="first-chat-request-key",
            )
        self.assertEqual(first, replay)
        self.assertEqual(first["agent_mode"], "fallback")
        record = c.claim_chat_request(
            self.token,
            "first-chat-request-key",
            __import__("hashlib").sha256(
                __import__("json").dumps(
                    {"message": body.message, "history": []},
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                ).encode("utf-8")
            ).hexdigest(),
        )
        self.assertEqual(record["status"], "complete")
        self.assertFalse(record["_created"])

    def test_fallback_chat_returns_server_side_pending_confirmation(self):
        dish = next(
            item for item in c.DISHES.values()
            if item["veg_type"] == "veg"
            and c.RESTAURANTS[item["restaurant_id"]]["city"] == "Mumbai"
            and c.RESTAURANTS[item["restaurant_id"]]["is_open"]
            and c.allowed(item, c.profile_for(self.token))
            and item["price"] <= 1000
        )
        c.add_to_cart(self.token, dish["id"], 1)
        with patch.dict("os.environ", {"GEMINI_API_KEY": "", "GOOGLE_API_KEY": ""}):
            result = chat(
                Chat(message="Please prepare checkout."),
                authorization=f"Bearer {self.token}",
                idempotency_key=None,
            )
        pending = result["pending_confirmation"]
        self.assertTrue(pending["confirmation_id"])
        self.assertEqual(pending["cart"]["items"][0]["dish_id"], dish["id"])
        self.assertIn("Reply yes", result["reply"])
        self.assertFalse(c.CONFIRMATIONS[pending["confirmation_id"]]["used"])

    def test_duplicate_add_tool_call_runs_once(self):
        dish = next(
            item for item in c.DISHES.values()
            if item["veg_type"] == "veg"
            and c.RESTAURANTS[item["restaurant_id"]]["city"] == "Mumbai"
            and c.RESTAURANTS[item["restaurant_id"]]["is_open"]
            and not (set(c.norm(a) for a in item.get("allergens", []))
                     & set(c.profile_for(self.token)["allergens"]))
        )

        function_call = pytypes.SimpleNamespace(
            name="add_to_cart",
            args={"dish_id": dish["id"], "quantity": 1},
        )
        first_response = pytypes.SimpleNamespace(
            function_calls=[function_call, function_call],
            candidates=[pytypes.SimpleNamespace(
                content=pytypes.SimpleNamespace(role="model", parts=[])
            )],
            text=None,
        )
        final_response = pytypes.SimpleNamespace(
            function_calls=[],
            candidates=[],
            text="The item was added to your cart.",
        )

        responses = [first_response, final_response]

        class FakeModels:
            def generate_content(self, **kwargs):
                return responses.pop(0)

        class FakeClient:
            def __init__(self, api_key):
                self.models = FakeModels()

        genai_module = pytypes.ModuleType("google.genai")
        genai_module.Client = FakeClient

        types_module = pytypes.ModuleType("google.genai.types")
        types_module.Part = FakePart
        types_module.Content = FakeContent
        types_module.AutomaticFunctionCallingConfig = FakeAutomaticFunctionCallingConfig
        types_module.GenerateContentConfig = FakeGenerateContentConfig
        genai_module.types = types_module

        google_module = pytypes.ModuleType("google")
        google_module.genai = genai_module

        with patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}), patch.dict(
            sys.modules,
            {
                "google": google_module,
                "google.genai": genai_module,
                "google.genai.types": types_module,
            },
        ):
            result = chat(
                Chat(message=f"Add one {dish['name']} to my cart."),
                authorization=f"Bearer {self.token}",
                idempotency_key=None,
            )

        cart = c.view_cart(self.token)
        self.assertEqual(cart["items"][0]["quantity"], 1)
        self.assertEqual(result["tool_trace"].count("add_to_cart"), 1)
        self.assertEqual(result["agent_mode"], "gemini")
        self.assertEqual(result["reply"], "The item was added to your cart.")


    def test_agent_multi_turn_make_it_two_dispatches_exact_quantity_update(self):
        dish = next(
            item for item in c.DISHES.values()
            if c.RESTAURANTS[item["restaurant_id"]]["city"] == "Mumbai"
            and c.RESTAURANTS[item["restaurant_id"]]["is_open"]
            and c.allowed(item, c.profile_for(self.token))
            and item["price"] * 2 <= 1000
        )
        c.add_to_cart(self.token, dish["id"], 1)
        call = pytypes.SimpleNamespace(
            name="update_cart_item",
            args={"dish_id": dish["id"], "quantity": 2},
        )
        result = self._run_mocked_agent(
            "Make it two.",
            [call],
            "Done — quantity is now two.",
            history=[
                {"role": "user", "content": "Add one of that dish."},
                {"role": "assistant", "content": f"I added {dish['name']}."},
            ],
        )
        cart = c.view_cart(self.token)
        self.assertEqual(cart["items"][0]["dish_id"], dish["id"])
        self.assertEqual(cart["items"][0]["quantity"], 2)
        self.assertEqual(result["tool_trace"], ["update_cart_item"])

    def test_agent_multi_turn_swap_dispatches_atomic_replacement(self):
        dishes = [
            item for item in c.DISHES.values()
            if c.RESTAURANTS[item["restaurant_id"]]["city"] == "Mumbai"
            and c.RESTAURANTS[item["restaurant_id"]]["is_open"]
            and c.allowed(item, c.profile_for(self.token))
            and item["price"] * 2 <= 1000
        ]
        self.assertGreaterEqual(len(dishes), 2)
        old, new = dishes[0], dishes[1]
        c.add_to_cart(self.token, old["id"], 2)
        call = pytypes.SimpleNamespace(
            name="replace_cart_item",
            args={"old_dish_id": old["id"], "new_dish_id": new["id"]},
        )
        result = self._run_mocked_agent(
            f"Swap {old['name']} for {new['name']}.",
            [call],
            "I replaced the dish.",
            history=[{"role": "assistant", "content": f"Your cart contains {old['name']}."}],
        )
        cart = c.view_cart(self.token)
        self.assertEqual([(x["dish_id"], x["quantity"]) for x in cart["items"]],
                         [(new["id"], 2)])
        self.assertEqual(result["tool_trace"], ["replace_cart_item"])

    def test_agent_ambiguous_edit_asks_without_mutating_cart(self):
        dish = next(
            item for item in c.DISHES.values()
            if c.RESTAURANTS[item["restaurant_id"]]["city"] == "Mumbai"
            and c.RESTAURANTS[item["restaurant_id"]]["is_open"]
            and c.allowed(item, c.profile_for(self.token))
        )
        c.add_to_cart(self.token, dish["id"], 1)
        before = dict(c.CARTS[self.token])
        result = self._run_mocked_agent(
            "2. Change that.",
            [],
            "Which item would you like me to change, and what would you like changed?",
            history=[{"role": "assistant", "content": "I added a dish and a drink."}],
        )
        self.assertEqual(c.CARTS[self.token], before)
        self.assertEqual(result["tool_trace"], [])

    def test_agent_can_retrieve_private_order_preference_memory(self):
        dish = next(
            item for item in c.DISHES.values()
            if c.RESTAURANTS[item["restaurant_id"]]["city"] == "Mumbai"
            and c.allowed(item, c.profile_for(self.token))
        )
        restaurant = c.RESTAURANTS[dish["restaurant_id"]]
        c.ORDERS["TG-MEMORY-1"] = {
            "order_id": "TG-MEMORY-1", "token": self.token, "status": "DELIVERED",
            "created_at": "2026-12-20T10:00:00+00:00",
            "cart": {"items": [{
                "dish_id": dish["id"], "name": dish["name"],
                "restaurant_id": restaurant["id"], "restaurant": restaurant["name"],
                "quantity": 1, "unit_price": dish["price"],
            }]},
        }
        call = pytypes.SimpleNamespace(
            name="get_order_preferences",
            args={"restaurant_name": restaurant["name"], "limit": 5},
        )
        result = self._run_mocked_agent(
            f"What is my usual from {restaurant['name']}?",
            [call],
            f"You previously ordered {dish['name']}.",
        )
        self.assertEqual(result["tool_trace"], ["get_order_preferences"])
        self.assertIn("previously ordered", result["reply"])


    def test_ambiguous_remove_with_multiple_cart_items_is_blocked(self):
        dishes = [
            item for item in c.DISHES.values()
            if c.RESTAURANTS[item["restaurant_id"]]["city"] == "Mumbai"
            and c.RESTAURANTS[item["restaurant_id"]]["is_open"]
            and c.allowed(item, c.profile_for(self.token))
        ][:2]
        self.assertEqual(len(dishes), 2)
        for dish in dishes:
            c.add_to_cart(self.token, dish["id"], 1)
        selected = dishes[0]
        call = pytypes.SimpleNamespace(
            name="update_cart_item",
            args={"dish_id": selected["id"], "quantity": 0},
        )
        before = c.view_cart(self.token)
        result = self._run_mocked_agent("Remove that.", [call], "Which item?")
        self.assertEqual(c.view_cart(self.token), before)
        self.assertEqual(result["tool_trace"], [])
        self.assertIn("Which cart item", result["reply"])

    def test_noun_only_answer_to_two_part_clarification_is_blocked(self):
        dishes = [
            item for item in c.DISHES.values()
            if c.RESTAURANTS[item["restaurant_id"]]["city"] == "Mumbai"
            and c.RESTAURANTS[item["restaurant_id"]]["is_open"]
            and c.allowed(item, c.profile_for(self.token))
        ][:2]
        for dish in dishes:
            c.add_to_cart(self.token, dish["id"], 1)
        call = pytypes.SimpleNamespace(
            name="replace_cart_item",
            args={"old_dish_id": dishes[0]["id"], "new_dish_id": dishes[1]["id"]},
        )
        before = c.view_cart(self.token)
        result = self._run_mocked_agent(
            "paneer",
            [call],
            "Please clarify.",
            history=[{
                "role": "assistant",
                "content": "Which item would you like to change, and what would you like changed?",
            }],
        )
        self.assertEqual(c.view_cart(self.token), before)
        self.assertEqual(result["tool_trace"], [])
        self.assertIn("action as well as the item", result["reply"])

    def test_explicit_cart_item_name_allows_targeted_removal(self):
        dishes = []
        for item in c.DISHES.values():
            if (
                c.RESTAURANTS[item["restaurant_id"]]["city"] == "Mumbai"
                and c.RESTAURANTS[item["restaurant_id"]]["is_open"]
                and c.allowed(item, c.profile_for(self.token))
                and all(item["name"] != existing["name"] for existing in dishes)
            ):
                dishes.append(item)
            if len(dishes) == 2:
                break
        self.assertEqual(len(dishes), 2)
        for dish in dishes:
            c.add_to_cart(self.token, dish["id"], 1)
        target = dishes[0]
        call = pytypes.SimpleNamespace(
            name="update_cart_item",
            args={"dish_id": target["id"], "quantity": 0},
        )
        result = self._run_mocked_agent(
            f"Remove {target['name']}.", [call], "Removed it."
        )
        cart = c.view_cart(self.token)
        self.assertEqual([item["dish_id"] for item in cart["items"]], [dishes[1]["id"]])
        self.assertEqual(result["tool_trace"], ["update_cart_item"])



    def test_requested_max_price_is_extracted_from_under_constraint(self):
        body = Chat(message="Find a vegetarian dish under ₹300.")
        self.assertEqual(_requested_max_price(body), 300)

    def test_bare_yes_after_multiple_options_is_not_mutation_confirmation(self):
        history = [{"role": "assistant", "content": "Would you like to explore other dishes, or proceed with your current cart?"}]
        cart = {"items": [{"dish_id": "D1", "name": "Paneer"}, {"dish_id": "D2", "name": "Dosa"}]}
        clarification = _mutation_confirmation_clarification("yes", history, cart, "add_to_cart")
        self.assertIsNotNone(clarification)

    def test_yes_can_confirm_one_specific_replacement_offer(self):
        history = [{"role": "assistant", "content": "Would you like to replace your current dish with Medu Vada (Large)?"}]
        cart = {"items": [{"dish_id": "D1", "name": "Mysore Masala Dosa"}]}
        self.assertTrue(_is_explicit_single_action_confirmation("yes", history, cart, "replace_cart_item"))
        self.assertIsNone(_mutation_confirmation_clarification("yes", history, cart, "replace_cart_item"))

    def test_under_price_limit_blocks_expensive_add_even_if_model_calls_tool(self):
        dish = next(item for item in c.DISHES.values()
                    if item["price"] > 300
                    and c.RESTAURANTS[item["restaurant_id"]]["city"] == "Mumbai"
                    and c.RESTAURANTS[item["restaurant_id"]]["is_open"]
                    and c.allowed(item, c.profile_for(self.token)))
        call = pytypes.SimpleNamespace(name="add_to_cart", args={"dish_id": dish["id"], "quantity": 1})
        before = c.view_cart(self.token)
        result = self._run_mocked_agent("Add one vegetarian dish under ₹300.", [call],
                                        "I could not add that dish.")
        self.assertEqual(c.view_cart(self.token), before)
        self.assertIn("add_to_cart", result["tool_trace"])



if __name__ == "__main__":
    unittest.main()
