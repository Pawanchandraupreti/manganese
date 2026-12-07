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

## Free Render deployment

The root [`render.yaml`](render.yaml) provisions two free resources in Singapore: one Docker web service and one PostgreSQL 16 database. [`Dockerfile.render`](Dockerfile.render) builds the React app and bundles it into the FastAPI image. FastAPI serves the SPA and API from the same origin, including API health and WebSocket paths. The web process binds to Render's `PORT`; the app converts Render's `postgresql://` URL to SQLAlchemy's `postgresql+asyncpg://` URL. Render generates distinct authentication secrets.

### Publish

1. Push the project, including `render.yaml` and `Dockerfile.render`, to GitHub or another Git provider connected to Render. Keep `.env` out of Git.
2. In Render, select **New → Blueprint**, connect the repository, and deploy from the branch containing `render.yaml`.
3. Apply the Blueprint using the free plans and wait for `manganese-intelligence` to become live.
4. Open the service's `onrender.com` URL, create your account, and check that Systems status is operational. There are no seeded credentials.

This is for demos and short-lived testing, not durable use. Render's free web service sleeps after 15 idle minutes, then can take about a minute to wake. Its filesystem is ephemeral, so uploaded files may be lost on a restart, redeploy, or sleep. The free Postgres database is limited to 1 GB and expires 30 days after creation; after expiry, there is a 14-day grace period to upgrade it before Render deletes its data. Export any database data you need before then. See [Render free plan limits](https://render.com/docs/free), [Blueprint configuration](https://render.com/docs/blueprint-spec), and [Docker port binding](https://render.com/docs/docker).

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
