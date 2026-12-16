# Auth service

The sign-in service for Daily Translation, and later for other apps. It is the OpenID Connect provider: apps send people here to sign in and get back signed ID tokens.

Built with Spring Boot 4.2 and Spring Security 7.2, whose Authorization Server is now part of Spring Security.

## What it does

- **Accounts:** registration with email and password (at least 12 characters by default). Passwords are hashed with Spring Security's delegating encoder (bcrypt).
- **Sign-in:** password, emailed one-time link, or passkey. A passkey is added after the first sign-in from the account page.
- **Tokens:** authorization code flow with PKCE required, OIDC discovery, JWKS and RP-initiated logout (`end_session_endpoint`). The ID token's `sub` is the account id (a UUID), so it never changes when the email does. With the `email` scope it adds `email` and `email_verified=false`.
- **Storage:** accounts, passkeys and one-time tokens in a database through Flyway (H2 file by default, Postgres in production). The RSA signing key is generated on first start and kept in `data/jwk.json` with owner-only permissions.

## Run

```bash
mvn spring-boot:run      # http://localhost:9000
mvn test                 # full sign-in flows against an in-memory database
```

Discovery is at http://localhost:9000/.well-known/openid-configuration.

## Configuration

Every setting is an environment variable; defaults are for local development only.

| Variable | Default | What it is |
| --- | --- | --- |
| `PORT` | `9000` | |
| `AUTH_ISSUER` | `http://localhost:9000` | Must match the app's `OIDC_ISSUER` exactly |
| `AUTH_DB_URL`, `AUTH_DB_USER`, `AUTH_DB_PASSWORD` | H2 file in `data/` | e.g. `jdbc:postgresql://host:5432/auth` |
| `AUTH_JWK_FILE` | `data/jwk.json` | Signing key. A secret: keep it out of git and back it up, or every token becomes invalid |
| `DAILY_TRANSLATION_CLIENT_ID` | `daily-translation` | |
| `DAILY_TRANSLATION_CLIENT_SECRET` | `{noop}dev-client-secret` | Use a hashed value in production, e.g. `{bcrypt}...` |
| `DAILY_TRANSLATION_REDIRECT_URI` | `http://localhost:8000/auth/callback` | |
| `DAILY_TRANSLATION_POST_LOGOUT_URI` | `http://localhost:8000/` | |
| `AUTH_PASSKEY_RP_ID`, `AUTH_PASSKEY_ORIGINS` | `localhost`, `http://localhost:9000` | The passkey domain and the origins allowed to use it |

To add another app, register another client under `spring.security.oauth2.authorizationserver.client` in `application.yml`.

## Not done yet

- Sign-in links are only written to the log. Plug in a real `MagicLinkSender` (a mail provider) before anyone else uses it.
- No second sign-in step (MFA) yet. Spring Security 7's `@EnableMultiFactorAuthentication` is the way to add it.
- Sign-in grants and consents are kept in memory, so a restart signs apps out mid-flow. Switch to the JDBC services before running more than one instance.
- Emails aren't verified, so `email_verified` is always false.
- No password reset or account deletion pages yet.
