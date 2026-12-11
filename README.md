# DocDrift

**Evidence-backed documentation drift detection for GitHub pull requests.**

DocDrift compares a bounded set of structured documentation claims with static source-code evidence. Its deterministic Python engine runs locally or in an asynchronous GitHub workflow; optional grounded language-model verification is available for unresolved supported claims.

[Open the DocDrift dashboard](https://doc-drift-delta.vercel.app/)

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![React 19](https://img.shields.io/badge/React-19-149ECA?logo=react&logoColor=white)](https://react.dev/)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)

## The problem

Source code changes faster than its documentation. A parameter default, environment variable, route, or CLI option can change in a pull request while the corresponding explanation remains unchanged. Reviewers must repeatedly find and compare these claims across files, and generic documentation checks do not necessarily establish whether a statement matches the implementation.

## The approach

DocDrift extracts supported claims from Markdown, indexes source code without executing it, and checks claims against repository evidence. Deterministic checks are authoritative for supported patterns. An optional LLM layer can examine selected unresolved claims, but its structured answers must cite supplied evidence and pass a trusted sufficiency check. Ambiguous claims remain unverifiable rather than being reported as confirmed drift.

Findings include document locations and source evidence. Eligible corrections are generated conservatively, rechecked against every supported claim in the edited region, and published only when the pull request revision and diff still match. GitHub checks and review comments report results; an authenticated dashboard provides repository selection, run history, evidence, suggestion previews, and maintainer feedback.

## Capabilities

| Area | Implemented behavior |
|---|---|
| Pull request analysis | Signed GitHub webhook intake, delivery deduplication, persisted jobs, and asynchronous ARQ processing. |
| Claim verification | Markdown extraction and deterministic checks for supported function parameters and defaults, CLI flags, environment reads/defaults, repository paths, Python version metadata, and static HTTP routes. |
| Evidence | Findings retain document locations and source snippets. Missing or ambiguous evidence generally produces an `unverifiable` result. |
| Corrections | Selected default-value mismatches can receive deterministic corrections; optional provider-generated candidates must pass edited-region re-verification and publication guards. |
| GitHub reporting | Check Runs, summary comments, and eligible inline findings or verified suggestions, with stale-head and idempotency protections. |
| Dashboard | GitHub OAuth, user-scoped repository discovery, explicit monitoring selection, analysis history, evidence, published correction previews, and feedback metrics. |
| Repository settings | A validated `.docdrift.yml` preview supports documented exclusions, claim ignores, severity, and comment limits. The maintainer commits the file to the repository. |
| Local tools | A Python CLI and optional read-only stdio MCP server reuse the deterministic core. |

Private repository analysis is supported through a short-lived, repository-scoped GitHub App token and a bounded archive checkout. Access still depends on the user's GitHub permissions and the App installation. Private scans use a conservative full scan; an unconfirmed diff disables inline suggestions.

## Architecture

```mermaid
flowchart LR
    Dev[Developer] -->|opens or updates PR| GH[GitHub repository]
    GH -->|signed PR webhook| API[FastAPI API<br/>Northflank]
    Browser[Maintainer browser] -->|HTTPS dashboard and /api requests| Vercel[Vercel React dashboard]
    Vercel -->|same-origin API proxy| API
    Browser <-->|OAuth authorization| GH
    API <-->|OAuth code exchange| GH
    API -->|sessions, repositories, runs, findings, feedback| DB[(PostgreSQL<br/>Northflank)]
    API -->|enqueue persisted run| Queue[(Aiven Valkey)]
    Queue --> Worker[ARQ worker<br/>Northflank]
    Worker -->|read and update run data| DB
    Worker -->|dequeue jobs| Queue
    Worker -->|pinned source, checks, comments| GH
    Worker --> Engine[DocDrift core<br/>extract, index, verify]
    Engine -. optional, disabled in hosted deployment .-> LLM[Configured Anthropic or local Ollama]
    GH -->|Check Runs and review comments| Dev
```

The API validates webhook signatures, persists delivery/run state, and enqueues work. The separate worker retrieves the pull request revision, runs analysis, persists findings, and publishes results. The dashboard uses the API's same-origin `/api` proxy. PostgreSQL stores application history; Valkey carries background jobs. The hosted LLM verification option is disabled.

## How a pull request is checked

1. A maintainer signs in with GitHub and connects repositories they are authorized to monitor.
2. A supported pull request event reaches the GitHub App webhook endpoint.
3. The API validates the signature and delivery, persists the run, and queues it.
4. The worker retrieves the event's pinned commit and analyzes repository documents and source.
5. The core extracts supported claims, builds a static index, and verifies claims deterministically.
6. Eligible unresolved claims may use the optional grounded provider; unsafe or unsupported conclusions abstain.
7. Findings and eligible verified suggestions are published through GitHub Checks and review comments.
8. The run, evidence, published suggestion, and explicit maintainer feedback are available in the dashboard.

For example, if the source declares `connect(timeout=120)` while the documentation says “The default timeout is 90 seconds,” DocDrift can report the numeric mismatch and cite both locations. The checker compares the numeric value; it does **not** independently verify that “seconds” is the correct unit.

## Technology

| Responsibility | Technologies |
|---|---|
| Frontend | React 19, TypeScript, Vite, TanStack Query, React Router |
| API | Python 3.12+, FastAPI, Pydantic, Uvicorn |
| Analysis core | Python AST indexing, Markdown-It parsing, deterministic checker registry |
| Persistence | PostgreSQL, SQLAlchemy async, Alembic |
| Background work | ARQ and Redis-compatible Valkey |
| GitHub integration | GitHub App webhooks, OAuth user authorization, Checks and review APIs |
| Optional AI | Anthropic API or local Ollama; disabled in the hosted deployment |
| Security | HMAC webhook validation, HTTPS/TLS, encrypted OAuth tokens, secure sessions and CSRF checks |
| Packaging and CI | Docker, Docker Compose, GitHub Actions, pytest, Ruff, mypy, Vitest, ESLint, TypeScript |

## Hosted deployment

| Component | Host | Role |
|---|---|---|
| Dashboard | [Vercel](https://doc-drift-delta.vercel.app/) | React frontend and same-origin `/api` proxy. |
| API | Northflank | FastAPI webhook, OAuth, repository, run, and feedback endpoints. |
| Worker | Northflank | Separate ARQ process for repository checkout, analysis, persistence, and GitHub publication. |
| Database | Northflank PostgreSQL | Persistent installations, repositories, runs, findings, suggestions, sessions, and feedback. |
| Job queue | Aiven Valkey | Redis-compatible queue for asynchronous analysis. |
| GitHub App | GitHub | User authorization, repository access, webhooks, checks, and review publication. |

The API and worker are separate services with scoped runtime secrets. External PostgreSQL and Valkey connections use TLS; PostgreSQL uses certificate and hostname verification. A hosted pull request workflow has been exercised on an isolated test repository, including a detected mismatch, a published verified suggestion, and a follow-up run with no active findings. This is a controlled functional check, not a service-level availability or production-accuracy guarantee. Hosting plans and resource limits can change; this project makes no permanent free-tier or uptime guarantee.

## Repository map

```text
apps/
  api/                  FastAPI routes, GitHub OAuth, persistence, migrations
  worker/               ARQ jobs, repository checkout, analysis and publication
  dashboard/            React application, API client and UI tests
  mcp/                  Optional local MCP server
packages/
  core/                 Claim extraction, source index, checkers and verification
  cli/                  Command-line interface
benchmark/              Synthetic benchmark harness and evaluation artifacts
docs/                   Architecture, supported claims, dashboard and MCP guides
tests/                  Python unit and integration tests
.github/workflows/      CI checks
Dockerfile              Shared API/worker image
docker-compose.yml      Local API, worker, PostgreSQL, Redis and migrations
pyproject.toml          Python workspace, extras and tooling configuration
```

## Getting started

### Use the hosted application

1. Open the [DocDrift dashboard](https://doc-drift-delta.vercel.app/) and choose **Continue with GitHub**.
2. If needed, install or update the DocDrift GitHub App and grant it access to selected repositories.
3. On **Repositories**, select which authorized repositories DocDrift should monitor. Synchronization imports availability; it does not scan every repository immediately.
4. Open or update a pull request in a connected repository to trigger analysis.
5. Review the GitHub Check Run and the run's evidence and any published suggestion in DocDrift.

### Run locally

The Python packages require Python 3.12 or newer. The full local stack also needs Node.js 20.19+ or 22.12+, npm, and Docker Desktop with its Linux engine. Configure a GitHub App with a webhook secret, App ID/slug/private key, and OAuth client credentials. Register `http://localhost:8000/auth/github/callback` as the local callback. Never commit real credentials.

From the repository root in PowerShell, prepare the local environment and PEM mount:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[api,dev]"
Copy-Item .env.example .env
New-Item -ItemType Directory -Force secrets
# Put the GitHub App PEM at secrets\github-app.pem.
# Edit .env with local values; use localhost callback and dashboard URLs.
```

Generate a Fernet session key for local use with the project's installed Python environment, then put the output in `.env` without sharing it:

```powershell
.\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Start the local stack. Compose applies Alembic migrations before starting the API and worker:

```powershell
docker compose up --build
```

In another PowerShell window, install and start the dashboard:

```powershell
npm --prefix apps/dashboard ci
Copy-Item apps/dashboard/.env.example apps/dashboard/.env.local
npm --prefix apps/dashboard run dev
```

The dashboard is at `http://localhost:5173`; the API is at `http://localhost:8000`. Use `/health` for API liveness and `/ready` to check API, PostgreSQL, and queue readiness. Local Compose uses a disposable development PostgreSQL configuration; do not reuse it in a shared or production environment. See the [Docker Compose configuration](docker-compose.yml) and [dashboard setup](docs/dashboard.md) for details.

For a local CLI-only install, install the core and CLI packages and run a scan:

```powershell
python -m pip install -e .\packages\core -e .\packages\cli
docdrift check --repo . --docs docs --source packages
```

The optional MCP adapter can be installed with `python -m pip install -e ".[mcp]"`; its tools run local deterministic scans and bounded evidence inspection over stdio. See [MCP documentation](docs/mcp.md).

## Security and reliability boundaries

- GitHub webhook bodies are size-bounded and must pass SHA-256 HMAC validation before processing.
- OAuth state is time-limited and integrity-protected. Mutating dashboard requests require CSRF validation; session cookies are secure in production and OAuth tokens are encrypted at rest.
- Repository and analysis access is checked against the signed-in user's GitHub access, active App installation, and explicit monitoring selection.
- Delivery/run handling is idempotent. Worker retries are bounded; publication checks the current pull request revision before posting.
- The engine parses source statically and does not execute repository code. Provider inputs are bounded, structured, citation-checked, and subject to deterministic evidence sufficiency.
- Candidate corrections are not published unless the edited document region verifies and the target is valid for the current pull request diff.

These controls describe implemented boundaries; they are not a claim that DocDrift has passed a comprehensive security audit.

## Testing and evaluation

The GitHub Actions workflow runs Python tests, Ruff, scoped Mypy, a reproducible synthetic benchmark and baseline check, a repository dogfood scan, and dashboard lint, typecheck, and unit tests. Dashboard production builds are also available locally.

The committed benchmark evaluates generated repositories, not human-labeled real projects. The recorded evaluation used engine revision `cd859c8`; later code changes may affect results. For seed 1337 and 60 synthetic repositories (1,080 labeled statements), it reported precision **1.000**, recall **0.809**, and F1 **0.895** (106 true positives, 0 false positives, 25 false negatives). Across three committed seeds, precision was 1.000 and recall ranged from 0.809 to 0.840. These results measure this synthetic dataset and harness only; real-world precision and recall are not established. The 0 false positives are 0 per 60 simulated repository/PR cases, not a real-world false-positive rate. See [benchmark results](benchmark/results/dd011/README.md) for per-type results, metric definitions, and reproduction commands.

Run the main checks from the repository root after installing `.[api,dev]`:

```powershell
python -m pytest -q
python -m ruff check
python -m mypy packages/core/src packages/cli/src
```

For dashboard tests and static checks:

```powershell
npm --prefix apps/dashboard ci
npm --prefix apps/dashboard run lint
npm --prefix apps/dashboard run typecheck
npm --prefix apps/dashboard test -- --reporter=dot
npm --prefix apps/dashboard run build
```

## Scope and limitations

Verification is strongest for supported, structured technical claims. Arbitrary natural-language explanations, dynamic Python behavior, all framework route patterns, and every CLI declaration are not comprehensively checked. Python source is the primary indexed implementation language. An `unverifiable` result is an abstention, not proof of correctness or drift.

LLM-assisted verification is optional and disabled in the hosted configuration. It has not demonstrated additional correct resolutions in the available live evaluation, so it should be treated as experimental. Synthetic benchmark performance is not production accuracy. Public and private repository behavior depends on the GitHub App's granted access, and private scans may omit inline suggestions when the exact diff cannot be confirmed.

Repository settings are supplied through `.docdrift.yml`; the dashboard can preview the supported configuration but does not commit it to a repository. The MCP server is a local read-only adapter, not a hosted dashboard or GitHub integration.

## Author

**Devansh Pandey** — developer and creator of DocDrift.

GitHub: [DevanshPandey1308](https://github.com/DevanshPandey1308)

## Further documentation

- [Architecture and verification contract](docs/architecture.md)
- [Supported claims and abstention behavior](docs/supported-claims.md)
- [Dashboard configuration](docs/dashboard.md)
- [MCP server](docs/mcp.md)
- [Synthetic benchmark methodology](benchmark/README.md)
- [Real-repository evaluation review packet](benchmark/real/REVIEW.md)
- [Docker Compose configuration](docker-compose.yml)
