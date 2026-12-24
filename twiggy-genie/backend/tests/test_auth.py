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
            "OTP_DEV_RETURN_CODE": "true",
        })
        self.env.start()
        self.db = patch.object(c, "_db_url", return_value=None)
        self.refresh = patch.object(c, "_refresh_state")
        self.db.start()
        self.refresh.start()
        c.TOKENS.clear()
        c.CARTS.clear()
        auth._LOCAL_USERS.clear()
        auth._LOCAL_OTPS.clear()
        self.client = TestClient(app)

    def tearDown(self):
        self.refresh.stop()
        self.db.stop()
        self.env.stop()

    def _register_and_verify(self):
        response = self.client.post("/api/auth/register", json={
            "full_name": "Test User",
            "email": "test@example.com",
            "phone": "+919876543210",
            "password": "correct-horse-battery",
            "diet": "veg",
            "city": "Bengaluru",
            "budget": 500,
            "allergens": ["peanuts"],
        })
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["verification_required"])
        self.assertEqual(len(body["dev_otp"]), 6)
        verify = self.client.post("/api/auth/otp/verify", json={
            "phone": "+919876543210",
            "otp": body["dev_otp"],
            "purpose": "verify_phone",
        })
        self.assertEqual(verify.status_code, 200, verify.text)
        return verify.json()

    def test_registration_allows_password_login_before_phone_verification(self):
        response = self.client.post("/api/auth/register", json={
            "full_name": "Test User",
            "email": "test@example.com",
            "phone": "+919876543210",
            "password": "correct-horse-battery",
        })
        self.assertEqual(response.status_code, 200)
        login = self.client.post("/api/auth/login", json={
            "email": "test@example.com", "password": "correct-horse-battery"
        })
        self.assertEqual(login.status_code, 200, login.text)
        self.assertFalse(login.json()["user"]["phone_verified"])

    def test_email_password_login_after_phone_verification(self):
        self._register_and_verify()
        response = self.client.post("/api/auth/login", json={
            "email": "TEST@example.com", "password": "correct-horse-battery"
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("token", response.json())

    def test_phone_otp_login(self):
        self._register_and_verify()
        sent = self.client.post("/api/auth/otp/send", json={
            "phone": "+919876543210", "purpose": "login"
        })
        self.assertEqual(sent.status_code, 200, sent.text)
        verified = self.client.post("/api/auth/otp/verify", json={
            "phone": "+919876543210",
            "otp": sent.json()["dev_otp"],
            "purpose": "login",
        })
        self.assertEqual(verified.status_code, 200, verified.text)
        self.assertIn("token", verified.json())

    def test_profile_update_keeps_bearer_auth(self):
        session = self._register_and_verify()
        response = self.client.patch("/api/profile",
            headers={"Authorization": "Bearer " + session["token"]},
            json={"city": "Mumbai", "budget": 900})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["city"], "Mumbai")
        self.assertEqual(response.json()["budget"], 900)

    def test_invalid_otp_is_rejected(self):
        self.client.post("/api/auth/register", json={
            "full_name": "Test User",
            "email": "test@example.com",
            "phone": "+919876543210",
            "password": "correct-horse-battery",
        })
        response = self.client.post("/api/auth/otp/verify", json={
            "phone": "+919876543210", "otp": "000000", "purpose": "verify_phone"
        })
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
