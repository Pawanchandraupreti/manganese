# Security review

## Controls verified in the repository

- Production application startup rejects missing/short/placeholder `SECRET_KEY` or `JWT_SECRET_KEY` values and rejects identical values. Compose sets `DEBUG=false` and reads secrets from an ignored root `.env` file.
- Compose publishes the frontend only on loopback by default, exposes the backend docs/API on loopback for host administration, and does not publish PostgreSQL. LLM keys are forwarded only to the backend container.
- REST operations require JWT authentication except health, registration, and login. Project access checks enforce membership; write operations require owner/editor access. Passwords are bcrypt-hashed. Runtime settings return provider-key presence only.
- Upload paths use generated storage names and supported formats/size limits; ZIP extraction validates archive members without extracting arbitrary paths.
- Nginx access logs record method and normalized path (`$uri`) rather than the full request target, so the workflow WebSocket query-string token is omitted from access logs.

## Residual risks and deployment requirements

- The frontend persists access tokens in localStorage. An XSS vulnerability could expose a token. Terminate TLS, apply a reviewed Content Security Policy, keep frontend dependencies current, and use trusted devices.
- WebSocket authentication uses a `token` query parameter because browser WebSocket APIs do not attach the normal Authorization header. Nginx access logs omit query strings, but external proxies, load balancers, browser tooling, or custom diagnostics must also avoid recording full request targets.
- User registration is open to visitors and there is no built-in login/register rate limiter, email verification, MFA, or account recovery. Add perimeter rate limits and identity controls for public deployments.
- Logout clears the client token but server-side revocation and session administration are not implemented; a copied token remains valid until expiry.
- The workflow queue and WebSocket event connections are process-local. Run one backend replica; do not treat a multi-replica deployment as safe without a shared queue, locks, and event transport.
- Compose is a single-host starting point. It does not provision TLS, a secrets manager, database backup automation, log retention, intrusion monitoring, or a formal vulnerability scan. Protect the host, configure an external TLS reverse proxy, back up both database and uploads, and test restoration.

## Verification boundary

Stage 17 verified configuration, image builds, migrations, container health, and the HTTP health path. It is not a penetration test, dependency audit beyond the recorded npm audit, or production infrastructure review.
