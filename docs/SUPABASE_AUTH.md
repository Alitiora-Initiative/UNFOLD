# Supabase Auth setup for UNFOLD

UNFOLD uses Supabase Auth for identity while keeping generated workspaces and source projects in its existing SQLite store. The server verifies each access token and uses its trusted subject claim as the owner ID. The browser never chooses or submits an owner ID.

## 1. Create a dedicated Supabase project

Use a Supabase project dedicated to UNFOLD. Do not reuse Space Ledger, Qawen, or another production application's database unless its owner explicitly approves that choice.

In the Supabase dashboard:

1. Open Authentication → Sign In / Providers.
2. Enable Email. Keep email confirmations enabled for public registration.
3. Set the Site URL to the exact deployed UNFOLD origin.
4. Add the deployed origin and the local development origin to the redirect URL allow-list.
5. To enable Google, configure the Google OAuth client details in Authentication → Providers → Google, then save the callback URL shown by Supabase in Google Cloud Console.

Google OAuth cannot work until those provider settings are configured in the Supabase dashboard. UNFOLD does not invent provider credentials.

## 2. Configure the UNFOLD server

Set these environment variables on the machine hosting FastAPI:

    APP_ENV=production
    SUPABASE_URL=https://YOUR_PROJECT_REF.supabase.co
    SUPABASE_PUBLISHABLE_KEY=sb_publishable_...
    AUTH_REQUIRED=true

Use the Supabase publishable key. Do not use a secret or service-role key in the browser, .env.example, the repository, or public configuration.

The deployment host must also receive its Hugging Face HF_TOKEN separately if hosted inference is enabled. A GitHub Actions secret is not automatically available to a deployed application.

## 3. Authentication flow

The browser uses the pinned @supabase/supabase-js 2.120.0 client for:

- Email/password sign-up.
- Email/password sign-in.
- Email-confirmation return to the application origin.
- Google OAuth (when enabled in Supabase).
- Password-reset email and secure password update.
- Session persistence, refresh, and sign-out.

The browser attaches the Supabase access token as an Authorization Bearer header to owner-scoped API requests.

## 4. Server verification and authorization

The FastAPI backend:

1. Requires the Bearer token on user-owned API routes whenever authentication is enabled.
2. Retrieves the signing key using Supabase's published JWKS endpoint at /auth/v1/.well-known/jwks.json.
3. Verifies ES256 or RS256 signature, issuer, authenticated audience, expiry and role.
4. Uses the verified JWT subject claim as the owner ID.
5. Adds that owner ID to every SELECT, INSERT, UPDATE and DELETE for applications and code projects.

It does not authorize using user_metadata, an email address, or a browser-submitted owner ID. A user who guesses another project's UUID receives 404 because the record is outside their owner scope.

## 5. Development and production modes

Local, single-user development:

    APP_ENV=development
    AUTH_REQUIRED=false

Production:

    APP_ENV=production
    AUTH_REQUIRED=true

Production always requires authentication, even if AUTH_REQUIRED is mistakenly set to false. If production auth is required but the Supabase URL/key are missing, the API fails closed with HTTP 503 instead of opening a shared workspace.

Do not expose local development mode to the public internet.

## 6. Existing SQLite data

The SQLite migration adds owner_id to existing application and code-project tables. Old records are preserved under owner local; they are not automatically transferred to the first signed-in account. Export and intentionally re-import or migrate any existing work to the correct account before enabling public multi-user access.

Supabase is the identity provider in this architecture, not the database for generated content. No Supabase database project is provisioned or changed by the repository code.

## 7. Pre-launch checklist

- [ ] Dedicated Supabase project created and chosen for UNFOLD.
- [ ] Email authentication and email confirmation configured.
- [ ] Site URL and redirect allow-list configured.
- [ ] Google provider configured (only if Google sign-in is desired).
- [ ] SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, and APP_ENV=production set on the deployment host.
- [ ] HF_TOKEN set separately if model inference is enabled.
- [ ] Sign-up, email confirmation, sign-in, password reset, Google OAuth, refresh and sign-out tested on the deployed domain.
- [ ] Two separate accounts tested to confirm workspace and code-project isolation.
- [ ] Existing local records reviewed before any intentional account migration.

Authentication and owner-scoped SQLite access are implemented and covered by automated tests. A live Supabase sign-in cannot be verified until a dedicated project and its provider settings are configured.


## Signing-key compatibility

Supabase recommends asymmetric signing keys where possible. UNFOLD verifies ES256, RS256 and EdDSA tokens against the project's public JWKS. If a project still issues legacy HS256 access tokens, UNFOLD does not attempt to store or use the shared JWT secret. It calls the project's Auth user endpoint over HTTPS with the publishable apikey and the user's Bearer token; Supabase Auth validates the token and returns the authoritative user ID. Invalid tokens remain rejected. A temporary Auth verification outage returns HTTP 503 instead of clearing the user's session.

This makes initial integration compatible with existing Supabase projects while allowing a later signing-key migration. Do not put the project's JWT signing secret or Supabase secret/service-role key in UNFOLD.
