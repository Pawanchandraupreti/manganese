# Deployment and operations

This guide describes the repository's Docker Compose deployment. It is a single-host starter stack; it is not a managed, multi-region, or internet-hardened deployment by itself.

## Requirements

- Docker Engine/Desktop with the Compose plugin.
- Host ports `8080` and `8000` available by default.
- Outbound access to container registries to pull base images. The browser also needs outbound access to the default OpenFreeMap style/tiles for the map basemap.

## Configure secrets

From the repository root, copy `.env.example` to `.env`. Generate three separate random values; Python is available on Windows, macOS, and Linux:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

Use separate 64-character hexadecimal outputs for `SECRET_KEY`, `JWT_SECRET_KEY`, and `POSTGRES_PASSWORD`. Hexadecimal avoids URL-reserved characters in the PostgreSQL connection URL. Never commit `.env`, share it in logs, or use the example placeholders. Production startup refuses placeholder, short, or identical app/JWT secrets.

Optional settings:

- `LLM_PROVIDER=demo` is the default and works without external model calls. For `openai`, `google`, or `anthropic`, set the provider, API key, and optional model. The LLM key is passed only to the backend container.
- `FRONTEND_BIND_ADDRESS=127.0.0.1` keeps the web application on loopback. `FRONTEND_PORT=8080` selects its host port.
- `BACKEND_PORT=8000` exposes backend docs and the API only on host loopback for local administration. PostgreSQL has no published host port.

Compose overrides `APP_ENV=production` and `DEBUG=false` for the backend. The development settings in `backend/.env.example` are used only when running the backend locally.

## Start and check

```powershell
docker compose config -q
docker compose up --build -d
docker compose ps
Invoke-RestMethod http://localhost:8080/api/v1/health
```

The backend waits for a healthy database, runs `alembic upgrade head`, and then starts FastAPI. The frontend waits until the backend health check passes. Expected readiness response:

```json
{"status":"ok","database":"ok"}
```

Open the application at `http://localhost:8080`. Backend OpenAPI docs are available on the host at `http://localhost:8000/docs` and `http://localhost:8000/openapi.json`; those backend bindings are loopback-only. The database is reachable by the backend on the internal Compose network and is not published to the host.

If a host port is already occupied or reserved by the operating system, set `FRONTEND_PORT` (for example, `18080`) and/or `BACKEND_PORT` in `.env`, then rerun Compose.

## Internet-facing host

Keep the Compose frontend and backend bound to loopback and place a maintained TLS reverse proxy in front of `127.0.0.1:8080`. Configure HTTPS, HSTS, request-size limits, access/rate controls for registration and login, and security headers (including a reviewed Content Security Policy). Preserve HTTP/1.1 WebSocket upgrade forwarding for `/api/v1/workflows/{id}/ws`. Restrict access to backend docs on port 8000. Do not expose the PostgreSQL port publicly.

The app currently has self-service registration and no built-in rate limiter, server-side session revocation, distributed workflow lock, or cross-replica WebSocket fanout. Run one backend replica. Use a trusted secrets manager, host firewall, monitored backups, and operating-system/container patch process for a real deployment. The browser stores bearer tokens in localStorage, so HTTPS and XSS prevention are important.

## Render deployment

The root [`render.yaml`](render.yaml) is the Render Blueprint for this repository. It defines three services in Singapore:

- `manganese-web`: public Nginx frontend, served over Render HTTPS.
- `manganese-api`: private FastAPI service; no public API hostname is exposed. Render generates distinct authentication secrets, and the service applies Alembic migrations before starting.
- `manganese-db`: managed PostgreSQL 16. The app converts Render's `postgresql://` connection URL to SQLAlchemy's `postgresql+asyncpg://` driver URL.

The frontend's Nginx configuration is rendered at container startup. Compose supplies `PORT=80` and `BACKEND_HOSTPORT=backend:8000`; Render supplies `PORT=10000` and the API's private `hostport`. This preserves same-origin API requests, forwards workflow WebSocket upgrades, and binds the public service to Render's assigned port.

### Publish

1. Push the reviewed repository to GitHub or another Git provider connected to Render. Keep `.env` out of Git.
2. In the Render Dashboard, select **New → Blueprint**, connect the repository, and deploy the Blueprint from the branch containing `render.yaml`.
3. Review the plan and estimated charges before confirming. The Blueprint uses a paid private API plan, a 1 GB persistent disk for uploads, and the smallest paid Postgres plan. Render's free Postgres expires after 30 days and is not suitable for durable app data. The frontend is free and may spin down after 15 idle minutes.
4. Wait for `manganese-web` to pass its health check, then open its `onrender.com` URL. Create the first user through the registration page; there are no seeded credentials.
5. For optional LLM calls, set `LLM_PROVIDER`, `LLM_API_KEY`, and optionally `LLM_MODEL` on `manganese-api` in Render's Environment page, then redeploy. The default `demo` provider makes no external model calls.

Keep the API at one instance: workflow scheduling and WebSocket coordination are process-local, and a Render disk is attached to one instance. A persistent disk also makes API redeploys briefly unavailable. Render Postgres is managed separately from the disk; back up the database and uploaded files together before major changes. Review current [Render Blueprint configuration](https://render.com/docs/blueprint-spec), [Docker port binding](https://render.com/docs/docker), [persistent disk limits](https://render.com/docs/disks), and [free plan limits](https://render.com/docs/free).

## Persistence, backups, and restore

Compose creates named volumes for PostgreSQL, uploads, and backend data. `docker compose down` preserves them; `docker compose down -v` deletes them. Back up the database and uploaded original files together, and test restoring into a separate environment.

PostgreSQL logical backup (run from the repository root while the stack is running):

```powershell
New-Item -ItemType Directory -Force .\backups | Out-Null
docker compose exec -T postgres pg_dump -U manganese -d manganese --no-owner --no-privileges > .\backups\manganese.sql
```

The upload volume is named `manganese_backend-uploads` with the default Compose project name. Archive it to the host (update the volume name if `COMPOSE_PROJECT_NAME` is customized):

```powershell
docker run --rm -v manganese_backend-uploads:/source -v "${PWD}/backups:/backup" alpine:3.21 tar -czf /backup/uploads.tar.gz -C /source .
```

For restore, stop the backend first. Restore the SQL dump into a fresh PostgreSQL database/volume before starting the backend; then restore the upload archive into the matching uploads volume. Migrations run when the backend starts. Do not test restore over the only live database.

## Update and shutdown

Back up database and uploads, update source and pinned inputs, then rebuild:

```powershell
docker compose up --build -d
docker compose ps
docker compose logs --tail 100 backend
```

Migrations are applied at backend startup. Keep a database backup and a tested rollback plan before deploying migrations to important data. Shut down without deleting persistent storage:

```powershell
docker compose down
```

## Local development

See the copy/paste backend and frontend setup in [README.md](README.md). Development uses SQLite and creates its schema automatically; production uses PostgreSQL and Alembic migrations. The API health route is `/api/v1/health`.
