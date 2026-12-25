"""Email/password and Google OAuth authentication for Twiggy Genie.

Email verification is temporarily disabled. Password reset still uses short-lived,
single-use tokens delivered through the Resend HTTPS API.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import json
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, EmailStr, Field

from . import commerce as c

router = APIRouter(prefix="/api/auth", tags=["authentication"])
_LOCAL_USERS: dict[str, dict[str, Any]] = {}
_LOCAL_ACTIONS: dict[str, dict[str, Any]] = {}
_GOOGLE_STATES: dict[str, datetime] = {}
ACTION_TTL = timedelta(minutes=30)


def _connect():
    if not c._db_url():
        return None
    conn = c._db_connect()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS twiggy_users (
            id TEXT PRIMARY KEY,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT,
            profile_token TEXT NOT NULL UNIQUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    # Migrate accounts created by the earlier phone-OTP implementation.
    conn.execute("ALTER TABLE twiggy_users DROP COLUMN IF EXISTS phone")
    conn.execute("ALTER TABLE twiggy_users DROP COLUMN IF EXISTS phone_verified")
    conn.execute("ALTER TABLE twiggy_users ALTER COLUMN password_hash DROP NOT NULL")
    conn.execute("ALTER TABLE twiggy_users ADD COLUMN IF NOT EXISTS google_sub TEXT")
    conn.execute("ALTER TABLE twiggy_users ADD COLUMN IF NOT EXISTS email_verified BOOLEAN NOT NULL DEFAULT FALSE")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS twiggy_users_google_sub_uq ON twiggy_users(google_sub) WHERE google_sub IS NOT NULL")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS twiggy_google_oauth_states (
            state_hash TEXT PRIMARY KEY,
            expires_at TIMESTAMPTZ NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS twiggy_email_actions (
            token_hash TEXT PRIMARY KEY,
            email TEXT NOT NULL,
            purpose TEXT NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    # OTP challenges are no longer part of the authentication system.
    conn.execute("DROP TABLE IF EXISTS twiggy_otp_challenges")
    return conn


def _email(value: str) -> str:
    return value.strip().lower()


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return "scrypt$" + salt.hex() + "$" + derived.hex()


def _password_ok(password: str, encoded: str | None) -> bool:
    if not encoded:
        return False
    try:
        _, salt_hex, digest_hex = encoded.split("$", 2)
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1)
        return hmac.compare_digest(actual.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def _row_user(row) -> dict | None:
    if not row:
        return None
    keys = ("id", "full_name", "email", "password_hash", "profile_token", "google_sub", "email_verified")
    return dict(zip(keys, row))


def _get_user(email: str) -> dict | None:
    conn = _connect()
    if conn is None:
        return _LOCAL_USERS.get(email)
    with conn:
        row = conn.execute(
            "SELECT id,full_name,email,password_hash,profile_token,google_sub,email_verified FROM twiggy_users WHERE email=%s",
            (email,),
        ).fetchone()
    return _row_user(row)


def _get_user_by_profile_token(profile_token: str) -> dict | None:
    conn = _connect()
    if conn is None:
        return next((u for u in _LOCAL_USERS.values() if u.get("profile_token") == profile_token), None)
    with conn:
        row = conn.execute(
            "SELECT id,full_name,email,password_hash,profile_token,google_sub,email_verified FROM twiggy_users WHERE profile_token=%s",
            (profile_token,),
        ).fetchone()
    return _row_user(row)


def _get_user_by_google_sub(sub: str) -> dict | None:
    conn = _connect()
    if conn is None:
        return next((u for u in _LOCAL_USERS.values() if u.get("google_sub") == sub), None)
    with conn:
        row = conn.execute(
            "SELECT id,full_name,email,password_hash,profile_token,google_sub,email_verified FROM twiggy_users WHERE google_sub=%s",
            (sub,),
        ).fetchone()
    return _row_user(row)


def _save_user(user: dict) -> None:
    conn = _connect()
    if conn is None:
        _LOCAL_USERS[user["email"]] = user
        return
    with conn:
        conn.execute("""
            INSERT INTO twiggy_users(id,full_name,email,password_hash,profile_token,google_sub,email_verified)
            VALUES (%(id)s,%(full_name)s,%(email)s,%(password_hash)s,%(profile_token)s,%(google_sub)s,%(email_verified)s)
            ON CONFLICT(email) DO UPDATE SET
              full_name=EXCLUDED.full_name,
              password_hash=COALESCE(EXCLUDED.password_hash,twiggy_users.password_hash),
              google_sub=COALESCE(EXCLUDED.google_sub,twiggy_users.google_sub),
              email_verified=twiggy_users.email_verified OR EXCLUDED.email_verified
        """, user)


def _update_user(email: str, **fields) -> None:
    if email in _LOCAL_USERS:
        _LOCAL_USERS[email].update(fields)
        return
    allowed = {"password_hash", "google_sub", "email_verified"}
    if set(fields) - allowed:
        raise ValueError("Unsupported account update")
    conn = _connect()
    if conn is None:
        return
    assignments = ", ".join(f"{key}=%s" for key in fields)
    with conn:
        conn.execute(f"UPDATE twiggy_users SET {assignments} WHERE email=%s", (*fields.values(), email))


def _store_google_state(state: str, expires: datetime) -> None:
    conn = _connect()
    if conn is None:
        _GOOGLE_STATES[state] = expires
        return
    with conn:
        conn.execute(
            "INSERT INTO twiggy_google_oauth_states(state_hash,expires_at) VALUES(%s,%s)",
            (_hash(state), expires),
        )


def _consume_google_state(state: str) -> bool:
    conn = _connect()
    if conn is None:
        expiry = _GOOGLE_STATES.pop(state, None)
        return bool(expiry and expiry > datetime.now(timezone.utc))
    with conn:
        row = conn.execute(
            "DELETE FROM twiggy_google_oauth_states WHERE state_hash=%s AND expires_at>NOW() RETURNING state_hash",
            (_hash(state),),
        ).fetchone()
    return row is not None


def _frontend_url() -> str:
    return os.getenv("FRONTEND_URL", "http://localhost:3000").rstrip("/")


def _send_email(to: str, subject: str, body: str) -> None:
    """Send transactional email through Resend's HTTPS API (Render-safe)."""
    api_key = os.getenv("RESEND_API_KEY")
    sender = os.getenv("RESEND_FROM_EMAIL", "onboarding@resend.dev")
    if not api_key:
        raise HTTPException(503, "Email delivery is not configured. Set RESEND_API_KEY on the backend.")

    payload = json.dumps({
        "from": sender,
        "to": [to],
        "subject": subject,
        "text": body,
    }).encode("utf-8")
    request = urllib.request.Request(
        "https://api.resend.com/emails",
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            if not 200 <= response.status < 300:
                raise HTTPException(502, "Email delivery is temporarily unavailable.")
            response.read()
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise HTTPException(502, "Email delivery is temporarily unavailable.") from exc


def _create_action(email: str, purpose: str) -> str:
    raw = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + ACTION_TTL
    conn = _connect()
    if conn is None:
        _LOCAL_ACTIONS[_hash(raw)] = {"email": email, "purpose": purpose, "expires_at": expires}
    else:
        with conn:
            conn.execute(
                "INSERT INTO twiggy_email_actions(token_hash,email,purpose,expires_at) VALUES(%s,%s,%s,%s)",
                (_hash(raw), email, purpose, expires),
            )
    return raw


def _consume_action(raw: str, purpose: str) -> str | None:
    token_hash = _hash(raw)
    conn = _connect()
    if conn is None:
        item = _LOCAL_ACTIONS.pop(token_hash, None)
        if not item or item["purpose"] != purpose or item["expires_at"] <= datetime.now(timezone.utc):
            return None
        return item["email"]
    with conn:
        row = conn.execute(
            "DELETE FROM twiggy_email_actions WHERE token_hash=%s AND purpose=%s AND expires_at>NOW() RETURNING email",
            (token_hash, purpose),
        ).fetchone()
    return row[0] if row else None


def _deliver_action(email: str, purpose: str) -> dict:
    raw = _create_action(email, purpose)
    label = "Verify your Twiggy Genie email" if purpose == "verify_email" else "Reset your Twiggy Genie password"
    link = f"{_frontend_url()}/?{ 'verify_email' if purpose == 'verify_email' else 'reset_password' }={raw}"
    result = {"message": "If the account is eligible, an email has been sent.", "expires_in_seconds": 1800}
    if os.getenv("APP_ENV", "production").lower() != "production" and os.getenv("AUTH_DEV_RETURN_TOKEN", "").lower() == "true":
        result["dev_token"] = raw
        return result
    _send_email(email, label, f"Hello,\n\nUse this one-time link within 30 minutes:\n{link}\n\nIf you did not request this, you can ignore this email.")
    return result


def _session(user: dict) -> dict:
    return {
        "token": user["profile_token"],
        "profile": c.profile_for(user["profile_token"]),
        "user": {"full_name": user["full_name"], "email": user["email"], "email_verified": bool(user["email_verified"])},
    }


class RegisterBody(BaseModel):
    full_name: str = Field(min_length=1, max_length=100)
    email: EmailStr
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


class EmailAction(BaseModel):
    email: EmailStr


class TokenBody(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class ResetPasswordBody(TokenBody):
    password: str = Field(min_length=10, max_length=128)


def _register(body: RegisterBody) -> dict:
    if body.diet not in {"veg", "jain", "eggetarian", "nonveg"}:
        raise HTTPException(422, "Unsupported diet")
    email = _email(str(body.email))
    if _get_user(email):
        raise HTTPException(409, "An account already exists for this email.")
    profile = body.model_dump(include={"diet", "allergens", "city", "budget", "address", "lat", "lng"})
    token = c.create_profile(profile)
    user = {
        "id": secrets.token_urlsafe(18), "full_name": body.full_name.strip(),
        "email": email, "password_hash": _password_hash(body.password),
        "profile_token": token, "google_sub": None, "email_verified": False,
    }
    _save_user(user)
    # Email verification is intentionally bypassed for the current launch phase.
    return {"message": "Account created. You are now signed in.", **_session(user)}


def _login(body: PasswordLogin) -> dict:
    user = _get_user(_email(str(body.email)))
    if not user or not _password_ok(body.password, user.get("password_hash")):
        raise HTTPException(401, "Invalid email or password.")
    # Email verification is temporarily disabled; password authentication remains required.
    return _session(user)


@router.get("/me")
def current_account(authorization: str | None = Header(default=None)):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Bearer token required")
    token = authorization.split(" ", 1)[1]
    try:
        c.profile_for(token)
    except c.CommerceError as exc:
        raise HTTPException(401, str(exc))
    user = _get_user_by_profile_token(token)
    if not user:
        raise HTTPException(404, "Account details not found")
    return {"full_name": user["full_name"], "email": user["email"],
            "email_verified": bool(user["email_verified"])}


@router.post("/register")
def register(body: RegisterBody):
    return _register(body)


@router.post("/login")
def password_login(body: PasswordLogin):
    return _login(body)


@router.post("/email/verification/send")
def resend_verification(body: EmailAction):
    email = _email(str(body.email))
    user = _get_user(email)
    if user and not user["email_verified"]:
        return _deliver_action(email, "verify_email")
    return {"message": "If the account is eligible, an email has been sent."}


@router.post("/email/verify")
def verify_email(body: TokenBody):
    email = _consume_action(body.token, "verify_email")
    if not email or not _get_user(email):
        raise HTTPException(400, "This verification link is invalid or expired.")
    _update_user(email, email_verified=True)
    user = _get_user(email)
    return _session(user)


@router.post("/password/forgot")
def forgot_password(body: EmailAction):
    email = _email(str(body.email))
    user = _get_user(email)
    response = {"message": "If an account exists for that email, a password-reset link has been sent."}
    if user:
        try:
            delivery = _deliver_action(email, "reset_password")
            if "dev_token" in delivery:
                response["dev_token"] = delivery["dev_token"]
        except HTTPException:
            # Avoid leaking account existence in the response.
            pass
    return response


@router.post("/password/reset")
def reset_password(body: ResetPasswordBody):
    email = _consume_action(body.token, "reset_password")
    if not email or not _get_user(email):
        raise HTTPException(400, "This password-reset link is invalid or expired.")
    _update_user(email, password_hash=_password_hash(body.password))
    return {"message": "Password updated. You can now sign in."}


@router.get("/google/start")
def google_start():
    client_id = os.getenv("GOOGLE_CLIENT_ID")
    redirect_uri = os.getenv("GOOGLE_REDIRECT_URI")
    if not client_id or not redirect_uri:
        raise HTTPException(503, "Google sign-in is not configured.")
    state = secrets.token_urlsafe(32)
    _store_google_state(state, datetime.now(timezone.utc) + timedelta(minutes=10))
    params = {
        "client_id": client_id, "redirect_uri": redirect_uri,
        "response_type": "code", "scope": "openid email profile",
        "state": state, "prompt": "select_account",
    }
    return RedirectResponse("https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params), status_code=302)


@router.get("/google/callback")
def google_callback(code: str | None = None, state: str | None = None, error: str | None = None):
    if error:
        return HTMLResponse("<html><body>Google sign-in was cancelled. You can close this window.</body></html>", status_code=400)
    if not state or not _consume_google_state(state) or not code:
        raise HTTPException(400, "Google sign-in state is invalid or expired.")
    client_id, client_secret, redirect_uri = (
        os.getenv("GOOGLE_CLIENT_ID"), os.getenv("GOOGLE_CLIENT_SECRET"), os.getenv("GOOGLE_REDIRECT_URI")
    )
    if not all((client_id, client_secret, redirect_uri)):
        raise HTTPException(503, "Google sign-in is not configured.")
    try:
        token_response = httpx.post(
            "https://oauth2.googleapis.com/token",
            data={"code": code, "client_id": client_id, "client_secret": client_secret,
                  "redirect_uri": redirect_uri, "grant_type": "authorization_code"},
            timeout=15,
        )
        token_response.raise_for_status()
        access_token = token_response.json()["access_token"]
        info_response = httpx.get(
            "https://www.googleapis.com/oauth2/v3/userinfo",
            headers={"Authorization": f"Bearer {access_token}"}, timeout=15,
        )
        info_response.raise_for_status()
        info = info_response.json()
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise HTTPException(502, "Google sign-in could not be completed.") from exc
    email = _email(info.get("email", ""))
    sub = info.get("sub")
    if not email or not sub or info.get("email_verified") is not True:
        raise HTTPException(403, "Google did not provide a verified email address.")
    user = _get_user_by_google_sub(sub) or _get_user(email)
    if not user:
        profile = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500,
                   "address": "", "lat": None, "lng": None}
        token = c.create_profile(profile)
        user = {"id": secrets.token_urlsafe(18), "full_name": info.get("name") or email.split("@")[0],
                "email": email, "password_hash": None, "profile_token": token,
                "google_sub": sub, "email_verified": True}
        _save_user(user)
    else:
        _update_user(email, google_sub=sub, email_verified=True)
        user = _get_user(email)
    session = _session(user)
    # The popup posts the bearer token only to the configured frontend origin.
    payload = __import__("json").dumps(session).replace("<", "\\u003c")
    origin = _frontend_url()
    html = f"""<!doctype html><html><body><p>Google sign-in complete. You can close this window.</p>
<script>if(window.opener){{window.opener.postMessage({payload},{origin!r});window.close();}}</script></body></html>"""
    return HTMLResponse(html)


@router.get("/health")
def auth_health():
    return {"status": "ok", "methods": ["google", "email_password"], "email_verification": False}
