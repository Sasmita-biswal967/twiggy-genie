# M1 Account Authentication

This release replaces phone-number OTP authentication with two account sign-in methods:
- Google OAuth 2.0 ("Continue with Google").
- Email/password, with email verification and password reset links.

## Endpoints

- `POST /api/auth/register`: create an account and send an email-verification link.
- `POST /api/auth/login`: email/password login; email must be verified.
- `POST /api/auth/email/verification/send`: resend verification email.
- `POST /api/auth/email/verify`: consume a single-use verification token.
- `POST /api/auth/password/forgot`: request a password-reset email (generic response avoids account enumeration).
- `POST /api/auth/password/reset`: consume a single-use reset token and set a new password.
- `GET /api/auth/google/start`: begin Google OAuth authorization-code flow.
- `GET /api/auth/google/callback`: validate the Google account and complete sign-in.
- `GET /api/auth/health`: report configured authentication methods.
- `PATCH /api/profile`: update profile fields using the existing bearer token.

Phone-number fields, OTP routes, mock SMS, and MSG91 integration have been removed from the new auth implementation. The legacy `POST /api/auth/signup` endpoint and `POST /api/eval/token` remain unchanged for evaluator/backward compatibility. Commerce REST and MCP continue using the existing profile bearer token.

## Required backend environment

Set these on Render (never commit secrets):

### Google OAuth
- `GOOGLE_CLIENT_ID`
- `GOOGLE_CLIENT_SECRET`
- `GOOGLE_REDIRECT_URI` — exact callback URL, e.g. `https://YOUR-BACKEND.onrender.com/api/auth/google/callback`
- `FRONTEND_URL` — exact deployed frontend origin, e.g. `https://YOUR-FRONTEND.vercel.app`

In Google Cloud Console, configure the OAuth consent screen and add the callback URL above as an authorized redirect URI. Add the deployed frontend domain to authorized JavaScript origins if requested by the console.

### Email delivery (Resend HTTPS API)
Configure these environment variables on Render; never commit the API key:
- `RESEND_API_KEY` — API key created in the Resend dashboard.
- `RESEND_FROM_EMAIL=onboarding@resend.dev` — temporary testing sender. With this shared sender, Resend restricts delivery to the email address associated with your Resend account. To send to arbitrary users, verify a domain you own in Resend and use a sender address on that domain.
- `FRONTEND_URL` — deployed frontend origin used to construct verification and reset links.

The backend sends through Resend's HTTPS API on port 443, avoiding SMTP egress restrictions on Render Free. Resend's free plan and sender restrictions still apply.

Set `APP_ENV=production`. Do not set `AUTH_DEV_RETURN_TOKEN=true` in production.

For local tests only, set `APP_ENV=development` and `AUTH_DEV_RETURN_TOKEN=true`. This returns verification tokens in API responses instead of sending email; it must never be enabled in production.

## Data and migration

PostgreSQL table `twiggy_users` stores email, password hash (nullable for Google-only accounts), Google subject, verification status, and the existing commerce profile token. Legacy phone and phone-verification columns are dropped during migration, along with the old OTP challenge table. Accounts created by the unmerged phone-auth draft will retain their email/password/profile token but lose the obsolete phone fields. Single-use, SHA-256-hashed email action tokens are stored in `twiggy_email_actions` with a 30-minute expiry.

The profile bearer token remains the identity used by the commerce API and MCP tools. Existing evaluator-token behavior is preserved.

## Validation before deployment

Run backend tests and frontend production build. Then configure Render environment variables and test:
1. Email/password registration and email verification.
2. Login blocked before verification and accepted after verification.
3. Forgot-password email and single-use password reset.
4. Google sign-in with a verified Google account.
5. Existing `/api/eval/token`, legacy signup, profile, cart, order, and MCP flows.

No production secrets are included in this repository.