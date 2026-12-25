import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import commerce as c
from app.main import app
from app import auth


class AuthApiTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "APP_ENV": "development",
            "AUTH_DEV_RETURN_TOKEN": "true",
        })
        self.env.start()
        self.db = patch.object(c, "_db_url", return_value=None)
        self.refresh = patch.object(c, "_refresh_state")
        self.db.start()
        self.refresh.start()
        c.TOKENS.clear()
        c.CARTS.clear()
        auth._LOCAL_USERS.clear()
        auth._LOCAL_ACTIONS.clear()
        auth._GOOGLE_STATES.clear()
        self.client = TestClient(app)

    def tearDown(self):
        self.refresh.stop()
        self.db.stop()
        self.env.stop()

    def _register(self):
        response = self.client.post("/api/auth/register", json={
            "full_name": "Test User",
            "email": "test@example.com",
            "password": "correct-horse-battery",
            "diet": "veg",
            "city": "Bengaluru",
            "budget": 500,
            "allergens": ["peanuts"],
        })
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertIn("token", body)
        self.assertFalse(body["user"]["email_verified"])
        return body

    def test_eval_token_returns_fresh_profile_bound_bearer(self):
        payload = {
            "diet": "jain",
            "allergens": ["peanuts"],
            "city": "Hyderabad",
            "budget": 500,
        }
        first = self.client.post("/api/eval/token", json=payload)
        second = self.client.post("/api/eval/token", json=payload)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.status_code, 200, second.text)
        token_a = first.json()["token"]
        token_b = second.json()["token"]
        self.assertNotEqual(token_a, token_b)
        profile = self.client.get(
            "/api/profile", headers={"Authorization": f"Bearer {token_a}"}
        )
        self.assertEqual(profile.status_code, 200, profile.text)
        self.assertEqual(profile.json()["diet"], "jain")
        self.assertEqual(profile.json()["allergens"], ["peanuts"])
        self.assertEqual(profile.json()["city"], "Hyderabad")
        self.assertEqual(profile.json()["budget"], 500)

    def test_eval_token_rejects_unsupported_diet(self):
        response = self.client.post("/api/eval/token", json={
            "diet": "pescatarian", "allergens": [], "city": "Bengaluru", "budget": 500
        })
        self.assertEqual(response.status_code, 422)

    def test_registration_signs_user_in_without_email_verification(self):
        response = self.client.post("/api/auth/register", json={
            "full_name": "Test User",
            "email": "test@example.com",
            "password": "correct-horse-battery",
        })
        self.assertEqual(response.status_code, 200)
        login = self.client.post("/api/auth/login", json={
            "email": "test@example.com", "password": "correct-horse-battery"
        })
        self.assertEqual(login.status_code, 200, login.text)
        self.assertIn('token', login.json())

    def test_email_password_login_after_verification(self):
        self._register()
        response = self.client.post("/api/auth/login", json={
            "email": "TEST@example.com", "password": "correct-horse-battery"
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("token", response.json())
        self.assertFalse(response.json()["user"]["email_verified"])

    def test_password_reset_token_is_single_use(self):
        self._register()
        sent = self.client.post("/api/auth/password/forgot", json={"email": "test@example.com"})
        self.assertEqual(sent.status_code, 200)
        self.assertIn("dev_token", sent.json())
        response = self.client.post("/api/auth/password/reset", json={
            "token": sent.json()["dev_token"], "password": "a-new-secure-password"
        })
        self.assertEqual(response.status_code, 200, response.text)
        again = self.client.post("/api/auth/password/reset", json={
            "token": sent.json()["dev_token"], "password": "another-secure-password"
        })
        self.assertEqual(again.status_code, 400)
        login = self.client.post("/api/auth/login", json={
            "email": "test@example.com", "password": "a-new-secure-password"
        })
        self.assertEqual(login.status_code, 200, login.text)

    def test_current_account_returns_identity_from_bearer_token(self):
        session = self._register()
        response = self.client.get(
            "/api/auth/me",
            headers={"Authorization": "Bearer " + session["token"]},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["full_name"], "Test User")
        self.assertEqual(response.json()["email"], "test@example.com")

    def test_profile_update_keeps_bearer_auth(self):
        session = self._register()
        response = self.client.patch(
            "/api/profile",
            headers={"Authorization": "Bearer " + session["token"]},
            json={"city": "Mumbai", "budget": 900},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["city"], "Mumbai")
        self.assertEqual(response.json()["budget"], 900)

    def test_profile_update_changes_food_and_delivery_preferences(self):
        session = self._register()
        headers = {"Authorization": "Bearer " + session["token"]}
        response = self.client.patch("/api/profile", headers=headers, json={
            "diet": "jain",
            "allergens": ["Peanut", "dairy", "peanuts"],
            "city": "Mumbai",
            "budget": 1200,
            "address": "12 Example Road",
            "lat": 19.076,
            "lng": 72.8777,
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["diet"], "jain")
        self.assertEqual(response.json()["allergens"], ["dairy", "peanuts"])
        self.assertEqual(response.json()["city"], "Mumbai")
        self.assertEqual(response.json()["budget"], 1200)
        self.assertEqual(response.json()["address"], "12 Example Road")
        self.assertEqual(response.json()["lat"], 19.076)
        self.assertEqual(response.json()["lng"], 72.8777)

        current = self.client.get("/api/profile", headers=headers)
        self.assertEqual(current.status_code, 200, current.text)
        self.assertEqual(current.json(), response.json())

    def test_profile_update_rejects_missing_authentication(self):
        response = self.client.patch("/api/profile", json={"budget": 900})
        self.assertEqual(response.status_code, 401)

    def test_profile_update_rejects_invalid_values(self):
        session = self._register()
        headers = {"Authorization": "Bearer " + session["token"]}
        for payload in (
            {"diet": "pescatarian"},
            {"budget": 0},
            {"budget": 100001},
            {"city": "   "},
            {"lat": 19.0},
            {"lng": 72.0},
            {"allergens": [" " ]},
        ):
            with self.subTest(payload=payload):
                response = self.client.patch("/api/profile", headers=headers, json=payload)
                self.assertEqual(response.status_code, 422, response.text)

    def test_profile_update_rejects_empty_patch(self):
        session = self._register()
        response = self.client.patch(
            "/api/profile",
            headers={"Authorization": "Bearer " + session["token"]},
            json={},
        )
        self.assertEqual(response.status_code, 422)

    def test_invalid_email_token_is_rejected(self):
        response = self.client.post("/api/auth/email/verify", json={"token": "x" * 32})
        self.assertEqual(response.status_code, 400)

    def test_google_signin_requires_configuration(self):
        with patch.dict(os.environ, {}, clear=True):
            response = self.client.get("/api/auth/google/start")
        self.assertEqual(response.status_code, 503)

    def test_phone_otp_routes_are_removed(self):
        response = self.client.post("/api/auth/otp/send", json={
            "phone": "+919876543210", "purpose": "login"
        })
        self.assertEqual(response.status_code, 404)

    def test_resend_email_uses_https_api(self):
        import json

        with patch.dict(os.environ, {
            "RESEND_API_KEY": "example-test-value",
            "RESEND_FROM_EMAIL": "onboarding@resend.dev",
        }):
            with patch("app.auth.urllib.request.urlopen") as send:
                send.return_value.__enter__.return_value.status = 200
                auth._send_email("owner@example.com", "Verify", "Click this link")

        request = send.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.resend.com/emails")
        self.assertEqual(request.get_header("Authorization"), "Bearer example-test-value")
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["to"], ["owner@example.com"])
        self.assertEqual(payload["from"], "onboarding@resend.dev")
        self.assertEqual(payload["subject"], "Verify")

    def test_resend_email_requires_api_key(self):
        from fastapi import HTTPException
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(HTTPException) as raised:
                auth._send_email("owner@example.com", "Verify", "Body")
        self.assertEqual(raised.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
