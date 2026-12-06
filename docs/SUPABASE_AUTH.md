# Supabase Auth setup for UNFOLD

UNFOLD uses Supabase Auth for identity while keeping generated workspaces and source projects in its existing SQLite store. The server verifies each access token and uses its trusted subject claim as the owner ID. The browser never chooses or submits an owner ID.

## 1. Create a dedicated Supabase project

Use a Supabase project dedicated to UNFOLD. Do not reuse Space Ledger, Qawen, or another production application's database unless its owner explicitly approves that choice.

In the Supabase dashboard:

1. Open Authentication → Sign In / Providers.
2. Enable Email. Separately confirm that email confirmation is required for public registration; enabling the Email provider alone does not prove the confirmation setting is enabled.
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

The deployment host must also receive its Hugging Face HF_TOKEN separately if hosted inference is enabled. GitHub organization secrets are available to a workflow only when that repository is included in the secret's access policy; they are not automatically available to a deployed application.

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

The dedicated UNFOLD Supabase project also has the application's PostgreSQL schema provisioned: core workspace/project/version/usage tables and the Build & Verify queue are present, and Row Level Security is enabled on each public table. Supabase Auth remains the identity provider. The application will use the Supabase PostgreSQL database for generated content only after a trusted server-side DATABASE_URL is configured on the API and worker hosts. SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY are not database credentials and must never be used as DATABASE_URL.

## 7. GitHub Actions verification

When the `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` organization secrets are available to this repository, CI makes a read-only request to `GET /auth/v1/settings`. It verifies that the Email provider is enabled, global signup is allowed, and email auto-confirm is off so new addresses require confirmation. The check does not create test users, send mail, validate redirect URLs, or prove SMTP deliverability. If the secrets are unavailable to Actions, the check reports SKIP rather than printing or exposing a key.

The Hugging Face check remains explicitly opt-in because a live inference request may consume paid provider credits. The workflow can run it through the `[hf-smoke]` push marker or by manually dispatching the workflow and selecting the billable check.

## 8. Email delivery and production readiness

Email provider enablement is separate from email confirmation and from delivery infrastructure. For production, keep confirmation enabled and configure a custom SMTP provider in Supabase Auth. The built-in test email service is not a production mailing service. A real test registration, confirmation link, sign-in and password-reset delivery must be completed on the deployed UNFOLD domain before launch.

## 9. Pre-launch checklist

- [ ] Dedicated Supabase project created and chosen for UNFOLD.
- [ ] Email authentication provider enabled (reported by operator; verify with the read-only CI check).
- [ ] Email confirmation is required for new accounts.
- [ ] Custom SMTP configured and real confirmation/recovery email delivery tested.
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


## 10. Database API exposure

UNFOLD uses Supabase Auth for identity only. The browser does not read or write application tables through the Supabase Data API; every workspace, code project, extension, build job and usage request goes through the authenticated FastAPI service.

The checked-in PostgreSQL security migration enables RLS and revokes direct table, sequence, function and public-schema access from `anon`, `authenticated` and `PUBLIC`. It also removes those grants from future application objects created by the API's database role. This is intentionally stricter than relying on RLS alone. A Supabase project with an "RLS enabled, no policy" notice is expected for these private tables; untrusted client roles have no direct table privileges at all.

Do not add client-side `.from("applications")`, `.from("code_projects")`, or similar queries. Use the authenticated UNFOLD API routes instead. Keep the server-side database URL private.
