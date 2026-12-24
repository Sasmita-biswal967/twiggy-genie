"""Account authentication for Twiggy Genie.

MSG91 owns OTP generation/verification in production. A mock provider is
available only outside production for local development and automated tests.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, EmailStr, Field

from . import commerce as c

router = APIRouter(prefix="/api/auth", tags=["authentication"])
_LOCAL_USERS: dict[str, dict[str, Any]] = {}
_LOCAL_OTPS: dict[tuple[str, str], dict[str, Any]] = {}


def _production() -> bool:
    return os.getenv("APP_ENV", "production").lower() == "production"


def _connect():
    if not c._db_url():
        return None
    conn = c._db_connect()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS twiggy_users (
            id TEXT PRIMARY KEY,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            phone TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            phone_verified BOOLEAN NOT NULL DEFAULT FALSE,
            profile_token TEXT NOT NULL UNIQUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS twiggy_otp_challenges (
            phone TEXT NOT NULL,
            purpose TEXT NOT NULL,
            provider TEXT NOT NULL,
            provider_request_id TEXT,
            otp_hash TEXT,
            expires_at TIMESTAMPTZ NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (phone, purpose)
        )
    """)
    return conn


def _email(value: str) -> str:
    return value.strip().lower()


def _phone(value: str) -> str:
    value = value.strip().replace(" ", "").replace("-", "")
    if value.startswith("00"):
        value = "+" + value[2:]
    if not value.startswith("+") and value.isdigit() and len(value) == 10:
        value = "+91" + value
    if not re.fullmatch(r"\+[1-9]\d{7,14}", value):
        raise HTTPException(422, "Enter a valid phone number with country code, e.g. +919876543210")
    return value


def _password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return "scrypt$" + salt.hex() + "$" + derived.hex()


def _password_ok(password: str, encoded: str) -> bool:
    try:
        _, salt_hex, digest_hex = encoded.split("$", 2)
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1)
        return hmac.compare_digest(actual.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def _get_user_by_email(email: str) -> dict | None:
    conn = _connect()
    if conn is None:
        return next((u for u in _LOCAL_USERS.values() if u["email"] == email), None)
    with conn:
        row = conn.execute(
            "SELECT id,full_name,email,phone,password_hash,phone_verified,profile_token "
            "FROM twiggy_users WHERE email=%s", (email,)
        ).fetchone()
    return _row_user(row)


def _get_user_by_phone(phone: str) -> dict | None:
    conn = _connect()
    if conn is None:
        return _LOCAL_USERS.get(phone)
    with conn:
        row = conn.execute(
            "SELECT id,full_name,email,phone,password_hash,phone_verified,profile_token "
            "FROM twiggy_users WHERE phone=%s", (phone,)
        ).fetchone()
    return _row_user(row)


def _row_user(row) -> dict | None:
    if not row:
        return None
    keys = ("id", "full_name", "email", "phone", "password_hash", "phone_verified", "profile_token")
    return dict(zip(keys, row))


def _insert_user(user: dict) -> None:
    conn = _connect()
    if conn is None:
        _LOCAL_USERS[user["phone"]] = user
        return
    with conn:
        conn.execute(
            "INSERT INTO twiggy_users(id,full_name,email,phone,password_hash,phone_verified,profile_token) "
            "VALUES (%(id)s,%(full_name)s,%(email)s,%(phone)s,%(password_hash)s,FALSE,%(profile_token)s)",
            user,
        )


def _mark_phone_verified(phone: str) -> None:
    conn = _connect()
    if conn is None:
        if phone in _LOCAL_USERS:
            _LOCAL_USERS[phone]["phone_verified"] = True
        return
    with conn:
        conn.execute("UPDATE twiggy_users SET phone_verified=TRUE WHERE phone=%s", (phone,))


def _otp_send(phone: str, purpose: str) -> dict:
    now = datetime.now(timezone.utc)
    conn = _connect()
    if conn is None:
        previous = _LOCAL_OTPS.get((phone, purpose))
        if previous and now - previous["created_at"] < timedelta(seconds=60):
            raise HTTPException(429, "Please wait before requesting another OTP")
    else:
        with conn:
            previous = conn.execute(
                "SELECT created_at FROM twiggy_otp_challenges WHERE phone=%s AND purpose=%s",
                (phone, purpose),
            ).fetchone()
        if previous and now - previous[0] < timedelta(seconds=60):
            raise HTTPException(429, "Please wait before requesting another OTP")

    authkey = os.getenv("MSG91_AUTHKEY")
    template_id = os.getenv("MSG91_OTP_TEMPLATE_ID")
    if authkey and template_id:
        try:
            response = httpx.post(
                "https://control.msg91.com/api/v5/otp",
                params={"template_id": template_id, "mobile": phone.lstrip("+"),
                        "otp_length": 6, "otp_expiry": 5},
                headers={"authkey": authkey, "content-type": "application/json"},
                json={}, timeout=12,
            )
            response.raise_for_status()
            payload = response.json()
            if payload.get("type") != "success":
                raise HTTPException(502, "SMS provider could not send the OTP")
            provider = "msg91"
            request_id = payload.get("request_id")
            otp_hash = None
        except httpx.HTTPError as exc:
            raise HTTPException(502, "SMS provider is temporarily unavailable") from exc
    else:
        if _production():
            raise HTTPException(503, "Phone authentication is not configured")
        code = f"{secrets.randbelow(1_000_000):06d}"
        provider, request_id = "mock", None
        otp_hash = hashlib.sha256((phone + ":" + purpose + ":" + code).encode()).hexdigest()

    expires = now + timedelta(minutes=5)
    if conn is None:
        _LOCAL_OTPS[(phone, purpose)] = {
            "provider": provider, "request_id": request_id, "otp_hash": otp_hash,
            "expires_at": expires, "created_at": now, "attempts": 0,
        }
    else:
        with conn:
            conn.execute(
                """INSERT INTO twiggy_otp_challenges
                   (phone,purpose,provider,provider_request_id,otp_hash,expires_at,attempts,created_at)
                   VALUES (%s,%s,%s,%s,%s,%s,0,%s)
                   ON CONFLICT(phone,purpose) DO UPDATE SET
                   provider=EXCLUDED.provider, provider_request_id=EXCLUDED.provider_request_id,
                   otp_hash=EXCLUDED.otp_hash, expires_at=EXCLUDED.expires_at,
                   attempts=0, created_at=EXCLUDED.created_at""",
                (phone, purpose, provider, request_id, otp_hash, expires, now),
            )
    result = {"message": "If the number is eligible, an OTP has been sent.", "expires_in_seconds": 300}
    if provider == "mock" and os.getenv("OTP_DEV_RETURN_CODE", "").lower() == "true":
        result["dev_otp"] = code
    return result


def _otp_verify(phone: str, purpose: str, code: str) -> bool:
    conn = _connect()
    if conn is None:
        challenge = _LOCAL_OTPS.get((phone, purpose))
    else:
        with conn:
            row = conn.execute(
                "SELECT provider,provider_request_id,otp_hash,expires_at,attempts "
                "FROM twiggy_otp_challenges WHERE phone=%s AND purpose=%s",
                (phone, purpose),
            ).fetchone()
        challenge = (dict(zip(("provider", "request_id", "otp_hash", "expires_at", "attempts"), row))
                     if row else None)
    if not challenge:
        return False
    if challenge["expires_at"] <= datetime.now(timezone.utc) or challenge["attempts"] >= 5:
        return False

    if challenge["provider"] == "msg91":
        authkey = os.getenv("MSG91_AUTHKEY")
        if not authkey:
            raise HTTPException(503, "Phone authentication is not configured")
        try:
            response = httpx.get(
                "https://control.msg91.com/api/v5/otp/verify",
                params={"otp": code, "mobile": phone.lstrip("+")},
                headers={"authkey": authkey}, timeout=12,
            )
            response.raise_for_status()
            valid = response.json().get("type") == "success"
        except httpx.HTTPError as exc:
            raise HTTPException(502, "SMS provider is temporarily unavailable") from exc
    else:
        supplied = hashlib.sha256((phone + ":" + purpose + ":" + code).encode()).hexdigest()
        valid = hmac.compare_digest(supplied, challenge["otp_hash"] or "")

    if not valid:
        if conn is None:
            challenge["attempts"] += 1
        else:
            with conn:
                conn.execute(
                    "UPDATE twiggy_otp_challenges SET attempts=attempts+1 WHERE phone=%s AND purpose=%s",
                    (phone, purpose),
                )
        return False

    if conn is None:
        _LOCAL_OTPS.pop((phone, purpose), None)
    else:
        with conn:
            conn.execute(
                "DELETE FROM twiggy_otp_challenges WHERE phone=%s AND purpose=%s",
                (phone, purpose),
            )
    return True


class SignupBody(BaseModel):
    full_name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    phone: str
    password: str = Field(min_length=10, max_length=128)
    diet: str = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: int = Field(default=500, ge=1, le=100000)
    address: str = ""
    lat: float | None = None
    lng: float | None = None


class PasswordLogin(BaseModel):
    email: EmailStr
    password: str


class OtpSend(BaseModel):
    phone: str
    purpose: str = "login"


class OtpVerify(BaseModel):
    phone: str
    otp: str = Field(pattern=r"^\d{4,9}$")
    purpose: str = "login"


def signup_account(body: SignupBody) -> dict:
    if body.diet not in {"veg", "jain", "eggetarian", "nonveg"}:
        raise HTTPException(422, "Unsupported diet")
    email, phone = _email(str(body.email)), _phone(body.phone)
    if _get_user_by_email(email) or _get_user_by_phone(phone):
        raise HTTPException(409, "An account already exists for this email or phone")
    profile = body.model_dump(include={"diet", "allergens", "city", "budget", "address", "lat", "lng"})
    token = c.create_profile(profile)
    user = {
        "id": secrets.token_urlsafe(18), "full_name": body.full_name.strip(),
        "email": email, "phone": phone, "password_hash": _password_hash(body.password),
        "phone_verified": False, "profile_token": token,
    }
    try:
        _insert_user(user)
    except Exception:
        raise HTTPException(409, "An account already exists for this email or phone")
    if os.getenv("MSG91_AUTHKEY") and os.getenv("MSG91_OTP_TEMPLATE_ID"):
        otp_result = _otp_send(phone, "verify_phone")
        return {"message": "Account created. Verify your phone to activate it.",
                "phone": phone, "verification_required": True, **otp_result}
    if _production():
        return {"message": "Account created. Email/password sign-in is ready; phone OTP will be available after SMS setup.",
                "phone": phone, "verification_required": False, "phone_verified": False}
    otp_result = _otp_send(phone, "verify_phone")
    return {"message": "Account created. Verify your phone to activate it.",
            "phone": phone, "verification_required": True, **otp_result}


def login_password(body: PasswordLogin) -> dict:
    user = _get_user_by_email(_email(str(body.email)))
    if not user or not _password_ok(body.password, user["password_hash"]):
        raise HTTPException(401, "Invalid email or password")
    return {"token": user["profile_token"], "profile": c.profile_for(user["profile_token"]),
            "user": {"full_name": user["full_name"], "email": user["email"],
                     "phone": user["phone"], "phone_verified": user["phone_verified"]}}


def send_login_otp(body: OtpSend) -> dict:
    phone = _phone(body.phone)
    if body.purpose not in {"login", "verify_phone"}:
        raise HTTPException(422, "Unsupported OTP purpose")
    user = _get_user_by_phone(phone)
    if not user:
        # Generic response avoids exposing account existence.
        return {"message": "If the number is eligible, an OTP has been sent.", "expires_in_seconds": 300}
    if body.purpose == "login" and not user["phone_verified"]:
        return {"message": "If the number is eligible, an OTP has been sent.", "expires_in_seconds": 300}
    return _otp_send(phone, body.purpose)


def verify_login_otp(body: OtpVerify) -> dict:
    phone = _phone(body.phone)
    if body.purpose not in {"login", "verify_phone"}:
        raise HTTPException(422, "Unsupported OTP purpose")
    if not _otp_verify(phone, body.purpose, body.otp):
        raise HTTPException(400, "Invalid or expired OTP")
    user = _get_user_by_phone(phone)
    if not user:
        raise HTTPException(400, "Invalid or expired OTP")
    if body.purpose == "verify_phone":
        _mark_phone_verified(phone)
        user["phone_verified"] = True
    return {"token": user["profile_token"], "profile": c.profile_for(user["profile_token"]),
            "user": {"full_name": user["full_name"], "email": user["email"], "phone": phone}}


@router.post("/register")
def register(body: SignupBody):
    return signup_account(body)


@router.post("/login")
def password_login(body: PasswordLogin):
    return login_password(body)


@router.post("/otp/send")
def otp_send(body: OtpSend):
    return send_login_otp(body)


@router.post("/otp/verify")
def otp_verify(body: OtpVerify):
    return verify_login_otp(body)
