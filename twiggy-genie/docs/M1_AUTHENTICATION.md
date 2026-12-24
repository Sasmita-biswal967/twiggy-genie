# M1 Account Authentication (feature branch)

This branch adds account registration, password login, phone OTP verification/login, and profile updates while retaining the existing evaluator token and MCP bearer-token behavior.

## Endpoints

- `POST /api/auth/register`: create an account with `full_name,email,phone,password` and profile fields. Sends phone-verification OTP.
- `POST /api/auth/login`: email/password login; phone must be verified.
- `POST /api/auth/otp/send`: send a login OTP for an existing verified phone.
- `POST /api/auth/otp/verify`: verify a login OTP and return the existing profile bearer token.
- `POST /api/auth/otp/verify` with purpose `verify_phone`: verify the phone after registration and activate the account.
- `PATCH /api/profile`: update one or more profile fields with the current bearer token.
- Existing `POST /api/eval/token`, legacy `POST /api/auth/signup`, and MCP bearer-token behavior are retained.

## Render environment

Set:
- `APP_ENV=production`
- `MSG91_AUTHKEY` (secret)
- `MSG91_OTP_TEMPLATE_ID`

Do not commit credentials or paste them into chat. Set them in Render's Environment settings. MSG91 template configuration must support its OTP API.

For local development only, set `APP_ENV=development`. The mock provider can return a test OTP only when `OTP_DEV_RETURN_CODE=true`. Never set that variable in production.

If MSG91 is not configured in production, registration still creates an account for email/password sign-in, but skips phone verification. Phone OTP login remains unavailable until MSG91 credentials and template are configured. This avoids locking out new users while no SMS provider account exists.

## Storage

When `DATABASE_URL` is configured, account records and OTP challenges are stored in PostgreSQL tables `twiggy_users` and `twiggy_otp_challenges`. Existing commerce profile/cart tokens remain the bearer identity used by REST and MCP.

## Important

This is the backend/API foundation. The current frontend still uses the legacy anonymous profile-creation screen; the sign-in/register/OTP screens must be wired to these endpoints in a follow-up before exposing account authentication in the deployed UI. Run backend tests and manually exercise registration, phone verification, email login, OTP login, profile update, and the existing MCP/evaluation flows before merging or deploying.
