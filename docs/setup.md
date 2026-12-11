# DocDrift setup

This guide covers a local CLI scan and the full Docker-backed dashboard stack. It uses placeholders for GitHub credentials; create and store real values only in local ignored files or a hosting provider's secret manager.

## Prerequisites

- Python 3.12 or newer.
- For the dashboard: Node.js 20.19+ or 22.12+ and npm.
- For the full stack: Docker Desktop with its Linux engine and Docker Compose.
- For GitHub integration: a GitHub App installed on a test repository, with webhook and OAuth settings configured as described below.

## CLI-only install

From the repository root, install the core and CLI packages, then scan a repository:

```powershell
python -m pip install -e .\packages\core -e .\packages\cli
docdrift check --repo . --docs docs --source packages
```

The CLI prints supported claims and their verdicts. Exit status `1` means it found a false claim; status `2` indicates an execution or configuration error. For JSON output, add `--format json`.

The included `tests/fixtures/env_defaults_repo` fixture intentionally contains a mismatch and can be used for a known-result example:

```powershell
docdrift check --repo tests/fixtures/env_defaults_repo --docs docs --source src
```

## Configure a local GitHub App

The dashboard login and pull request workflow require a GitHub App. Use a test repository for initial setup. Keep the App private unless you intend to offer it to other GitHub accounts.

Configure the App with:

- A webhook URL pointing to your publicly reachable API, ending in `/webhooks/github`.
- A generated webhook secret.
- Repository permissions required by the application: **Checks: Read and write**, **Pull requests: Read and write**, and **Contents: Read-only**; Metadata is mandatory read-only. Subscribe to **Pull request** events. Confirm the current requirements in the GitHub App settings before installation.
- A user authorization callback URL of `http://localhost:8000/auth/github/callback` for local development.
- A Setup URL pointing to the dashboard's `/repositories` route. Enable redirect after installation changes. Do not enable the option that sends installation-time authorization to the OAuth callback; the dashboard setup route completes installation onboarding.

Register the App's OAuth client ID and client secret for the dashboard sign-in flow. The OAuth redirect URI must match exactly. For local development use `http://localhost:8000/auth/github/callback`; production should use the hosted dashboard's same-origin API proxy callback as described in [dashboard setup](dashboard.md).

## Configure local environment

Create a virtual environment, install API and development dependencies, copy the safe template, and create the private-key mount directory:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[api,dev]"
Copy-Item .env.example .env
New-Item -ItemType Directory -Force secrets
```

Place the GitHub App PEM at `secrets\github-app.pem`. Edit `.env` locally and replace the placeholders. Do not commit `.env` or the PEM file. The template contains:

- `DOCDRIFT_GITHUB_WEBHOOK_SECRET`
- `DOCDRIFT_GITHUB_APP_ID`, `DOCDRIFT_GITHUB_APP_SLUG`, and `DOCDRIFT_GITHUB_APP_PRIVATE_KEY_PATH`
- `DOCDRIFT_GITHUB_OAUTH_CLIENT_ID` and `DOCDRIFT_GITHUB_OAUTH_CLIENT_SECRET`
- `DOCDRIFT_SESSION_ENCRYPTION_KEY`
- Local `DOCDRIFT_GITHUB_OAUTH_REDIRECT_URI` and `DOCDRIFT_DASHBOARD_ORIGIN`
- Development cookie setting `DOCDRIFT_DASHBOARD_COOKIE_SECURE=false`
- Local PostgreSQL and Redis URLs used by Compose

Generate a Fernet key using the installed Python environment. Copy the output directly into `.env`; do not post it in logs, chat, or source control:

```powershell
.\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

The optional LLM integration is disabled by default. Keep `DOCDRIFT_LLM_ENABLED=false` unless you intentionally configure an approved provider. The project supports Anthropic and local Ollama; neither is required for deterministic checks.

## Start the full local stack

From the repository root, start PostgreSQL, Redis, the migration service, API, and worker:

```powershell
docker compose up --build
```

Compose runs Alembic migrations before the API and worker. Keep this terminal open to view service logs. To stop the local services, press `Ctrl+C`; use `docker compose down` when you want to stop and remove the Compose containers and network. Do not add `-v` unless you explicitly intend to remove the local database volume.

Check the API from another PowerShell window:

```powershell
Invoke-RestMethod http://localhost:8000/health
Invoke-RestMethod http://localhost:8000/ready
```

`/health` checks API liveness. `/ready` reports API, PostgreSQL, and queue readiness.

## Start the dashboard

In a second PowerShell window, install dependencies, copy the local dashboard environment template, and start Vite:

```powershell
npm --prefix apps/dashboard ci
Copy-Item apps/dashboard/.env.example apps/dashboard/.env.local
npm --prefix apps/dashboard run dev
```

Open `http://localhost:5173`. The Vite development server uses the configured local API. Set `VITE_API_BASE_URL` in `apps/dashboard/.env.local` only when the API runs at a different origin. Set `DOCDRIFT_DASHBOARD_ORIGIN` in `.env` to the exact dashboard origin (`http://localhost:5173`) so credentialed CORS and the OAuth redirect are correct.

Choose **Continue with GitHub**. After authorization, visit **Repositories**, sync the repositories visible to both the signed-in user and the GitHub App installation, then select which repositories to monitor. Synchronization imports authorized repository availability; it does not automatically analyze every repository. A supported pull request event triggers analysis.

## Run API or worker separately

Use these only when PostgreSQL and Redis are already available and the shell has the required environment variables loaded. For most local development, Docker Compose starts the services together.

API:

```powershell
.\.venv\Scripts\uvicorn.exe docdrift_api.main:app --reload
```

Worker:

```powershell
.\.venv\Scripts\python.exe -m docdrift_worker.worker
```

The API and worker need database, queue, and GitHub App runtime configuration. OAuth and dashboard session settings are API-specific. Do not copy production secrets into a shared development shell.

## Webhook testing

GitHub needs a public HTTPS URL to deliver events to a local API. If using a tunnel, forward it to `localhost:8000` and set the GitHub App webhook URL to `<tunnel-origin>/webhooks/github`. Keep the webhook secret identical between the App and local API environment. Do not commit it.

Create a test branch and open a pull request in an installed test repository. A supported `opened`, `synchronize`, or `reopened` pull request event should create a run. The worker checks out the event's pinned commit, analyzes it, and publishes an eligible Check Run and summary comment. Check GitHub App **Advanced → Recent deliveries**, `docker compose logs -f api worker`, the dashboard run history, and the pull request. A successful webhook intake returns HTTP `202`; duplicate or ignored deliveries may return `200`.

## Dashboard and API checks

Dashboard commands from the repository root:

```powershell
npm --prefix apps/dashboard run lint
npm --prefix apps/dashboard run typecheck
npm --prefix apps/dashboard test -- --reporter=dot
npm --prefix apps/dashboard run build
```

Python checks after installing `.[api,dev]`:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check
.\.venv\Scripts\python.exe -m mypy packages/core/src packages/cli/src
```

For the CI workflow and synthetic benchmark reproduction steps, see the [benchmark guide](../benchmark/README.md). Synthetic benchmark results are not a substitute for independently labeled real-world evaluation.

## Hosted configuration reference

The current hosted architecture uses Vercel for the dashboard, Northflank for the API, worker, and PostgreSQL, and Aiven Valkey for the queue. Production values belong in the respective providers' secret managers; use [.env.production.example](../.env.production.example) as a variable-name and format reference, never as a source of real credentials.

Production must use HTTPS, `DOCDRIFT_ENVIRONMENT=production`, `DOCDRIFT_DASHBOARD_COOKIE_SECURE=true`, a Fernet session key, and externally hosted PostgreSQL and Valkey endpoints with TLS verification enabled. The dashboard is served through a same-origin `/api` proxy. Register the matching GitHub OAuth callback at `https://<dashboard-domain>/api/auth/github/callback`; configure the GitHub App Setup URL to `https://<dashboard-domain>/repositories` and its webhook to `https://<api-domain>/webhooks/github`.

Restrict secret access by service: OAuth client credentials, webhook secret, dashboard origin, and session encryption key belong only to the API. The worker requires database, queue, and GitHub App credentials for repository analysis and publication. Avoid exposing the private key to services that do not authenticate as the GitHub App.

See the [dashboard guide](dashboard.md) and [architecture guide](architecture.md) for additional implementation context. Provider plans, deployment steps, and limits can change; verify current provider settings before operating a hosted deployment.
