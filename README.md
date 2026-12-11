# DocDrift

**Evidence-backed documentation drift detection for GitHub pull requests.**

DocDrift compares supported documentation claims with static source-code evidence. Its deterministic Python engine runs locally or in an asynchronous GitHub workflow. Optional LLM verification is experimental and disabled in the hosted deployment.

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![React 19](https://img.shields.io/badge/React-19-149ECA?logo=react)](https://react.dev/)
[![CI](https://github.com/DevanshPandey1308/DocDrift/actions/workflows/ci.yml/badge.svg)](https://github.com/DevanshPandey1308/DocDrift/actions/workflows/ci.yml)

## Links

| | Link |
|---|---|
| Live dashboard | [doc-drift-delta.vercel.app](https://doc-drift-delta.vercel.app/) |
| Source repository | [github.com/DevanshPandey1308/DocDrift](https://github.com/DevanshPandey1308/DocDrift) |
| Project documentation | [docs/](docs/) |
| Setup guide | [Local development and configuration](docs/setup.md) |

## The problem

Source code can change while its documentation stays the same. A pull request might alter a parameter default, environment variable, route, or CLI option without updating the explanation. Reviewers then have to locate and compare those details across files.

## The solution

DocDrift extracts a bounded set of structured claims from Markdown and checks them against a static index of repository source. Supported, unambiguous patterns receive deterministic verdicts. Missing or ambiguous evidence remains unverifiable; arbitrary prose and dynamic behavior are outside the current checker scope.

Each finding points to its documentation and source evidence. Eligible default-value corrections can be proposed deterministically. Every correction must pass edited-region verification and current pull request checks before publication. Optional provider-generated candidates use the same safeguards.

## How it works

1. A maintainer signs in with GitHub and selects repositories they are authorized to monitor.
2. A supported pull request event reaches the GitHub App webhook.
3. The API verifies the signature, deduplicates the delivery, persists a run, and queues analysis.
4. The worker checks out the event's pinned commit and reads the repository's documents and source.
5. The core extracts supported claims, builds a static source index, and runs deterministic checks.
6. Eligible unresolved claims may be sent to an optional grounded LLM provider; unsupported or unsafe conclusions abstain.
7. DocDrift saves findings and publishes GitHub Checks, comments, and eligible verified suggestions.
8. Maintainers review evidence, run history, suggestions, and explicit feedback in the dashboard.

```mermaid
flowchart LR
    PR[Pull request] -->|signed event| API[FastAPI API<br/>Northflank]
    Browser[Maintainer] --> Vercel[Vercel React dashboard]
    Vercel -->|same-origin /api| API
    Browser <-->|OAuth| GH[GitHub App]
    API <-->|OAuth and repository access| GH
    API --> DB[(PostgreSQL<br/>Northflank)]
    API --> Queue[(Aiven Valkey)]
    Queue --> Worker[ARQ worker<br/>Northflank]
    Worker --> Core[Python analysis core]
    Worker --> DB
    Worker --> GH
    Core -. optional provider .-> LLM[Anthropic or local Ollama]
```

The API handles authentication, webhook intake, persistence, and job submission. The separate worker performs analysis and GitHub publication. PostgreSQL stores application data; Valkey carries background jobs. The hosted LLM option is disabled.

## Features

- **Deterministic claim checks** for supported Python parameter defaults, CLI flags, environment variable reads and defaults, repository paths, Python version metadata, and static HTTP routes. See [supported claims](docs/supported-claims.md).
- **Bounded numeric comparisons** for default-value findings; the checker compares the number and does not independently verify a described unit such as seconds.
- **Evidence-backed findings** with document locations, source references, and conservative `unverifiable` outcomes when evidence is insufficient.
- **GitHub pull request workflow** with signature-checked webhooks, idempotent delivery handling, asynchronous analysis, Check Runs, and summary comments.
- **Verified correction suggestions** for eligible findings, guarded by re-verification, current diff checks, and pull request head validation.
- **Private repository analysis** using short-lived, repository-scoped GitHub App access and bounded archive checkout; uncertain diffs disable inline suggestions.
- **Multi-user dashboard** with GitHub sign-in, user-scoped repository discovery, explicit monitoring selection, analysis history, evidence, and persisted maintainer feedback.
- **Repository-level controls** through a validated `.docdrift.yml` preview for exclusions, claim ignores, severity, and comment limits; maintainers commit the configuration themselves.
- **Local developer tools** through the CLI and an optional read-only stdio MCP server that reuses the deterministic core.

## Technology and hosted deployment

| Part | Technology and current host |
|---|---|
| Dashboard | React 19, TypeScript, Vite, TanStack Query; Vercel |
| API | Python 3.12+, FastAPI, Pydantic, Uvicorn; Northflank |
| Worker | ARQ, Python; separate Northflank service |
| Analysis | Python AST, Markdown-It, deterministic checker registry |
| Database | PostgreSQL with SQLAlchemy async and Alembic; Northflank |
| Queue | Redis-compatible Valkey; Aiven |
| GitHub integration | GitHub App webhooks, OAuth, Checks, and review APIs |
| Optional LLM | Anthropic or local Ollama; experimental and disabled in hosted deployment |
| Quality tools | pytest, Ruff, mypy, Vitest, ESLint, TypeScript, GitHub Actions |

The hosted dashboard uses a same-origin `/api` proxy to the API. External database and queue connections use TLS; PostgreSQL certificate and hostname verification are enabled. A controlled test-repository pull request exercised drift detection, verified suggestion publication, and a follow-up run with no active findings. This is functional evidence, not an availability, service-level, or real-world accuracy guarantee. Hosting plans and limits can change; no permanent free-tier guarantee is made.

## Security & Reliability

- Webhook bodies are size-bounded and HMAC-SHA-256 verified. Delivery handling is idempotent, worker retries are bounded, and publication checks the current pull request revision.
- OAuth state is time-limited and integrity-protected. Mutating requests use CSRF validation; production cookies are secure, and OAuth tokens are encrypted at rest.
- Repository and analysis access is scoped to the signed-in user's GitHub access, an active App installation, and explicit monitoring selection.
- Repository source is parsed statically, never executed. Optional provider inputs are bounded and citation-checked; corrections require edited-region verification and a current diff target.

These describe implemented safeguards and do not constitute a security certification.

## Repository structure

```text
apps/
  api/                  FastAPI routes, OAuth, persistence, migrations
  worker/               ARQ jobs, checkout, analysis, GitHub publication
  dashboard/            React UI, API client, and frontend tests
  mcp/                  Optional local MCP server
packages/
  core/                 Claim extraction, source index, checkers, verification
  cli/                  Command-line interface
benchmark/              Synthetic benchmark harness and reports
docs/                   Architecture, setup, claim support, dashboard, MCP
tests/                  Python unit and integration tests
.github/workflows/      CI checks
Dockerfile              Shared API and worker image
docker-compose.yml      Local API, worker, PostgreSQL, Redis, and migrations
pyproject.toml          Python workspace and tooling configuration
```

## Quick start

Install the local CLI and run the included fixture, which intentionally contains one mismatch:

```powershell
python -m pip install -e .\packages\core -e .\packages\cli
docdrift check --repo tests/fixtures/env_defaults_repo --docs docs --source src
```

Expected finding (the command exits with status `1` because the fixture contains drift):

```text
FALSE docs/README.md:2 [default_value] `DOCDRIFT_WRONG` defaults to 20
  Documented default 20 differs from environment-variable default 30.
```

For the full Docker-backed API, worker, database, GitHub App, and dashboard setup, see [docs/setup.md](docs/setup.md).

## Testing & Benchmarks

GitHub Actions runs Python tests, Ruff, scoped Mypy, migrations, a synthetic benchmark and baseline check, a repository dogfood scan, and dashboard lint, typecheck, and unit tests.

The committed synthetic evaluation was produced with engine revision `cd859c8`. For seed 1337 and 60 generated repositories (1,080 labeled statements), it reported precision **1.000**, recall **0.809**, and F1 **0.895** (TP 106, FP 0, FN 25). Across three seeds, recall ranged from **0.809 to 0.840**. These generated fixtures do not establish real-world accuracy; the zero false positives are measured across 60 simulated repository/PR cases. Definitions and reproduction steps are in the [benchmark methodology](benchmark/README.md) and [evaluation reports](benchmark/results/dd011/README.md).

Run core checks after installing the development dependencies:

```powershell
python -m pytest -q
python -m ruff check
python -m mypy packages/core/src packages/cli/src
npm --prefix apps/dashboard run lint
npm --prefix apps/dashboard run typecheck
npm --prefix apps/dashboard test -- --reporter=dot
```

## Scope and next steps

Current claim extraction targets a defined set of documentation phrasing and Python source patterns. It does not prove arbitrary prose, dynamic runtime behavior, or claims outside those patterns. LLM verification remains optional and experimental; the available live evaluation added no correctly resolved claims. The real-world review packet has not established human-labeled precision or recall.

Next evaluation work should measure performance on independently labeled repositories and broaden supported claim patterns only when evidence and regression coverage justify it. Production operations should continue to monitor hosting limits, recovery, and credential rotation.

## Author

**Devansh Pandey** — creator of DocDrift, building tools that help teams keep technical documentation grounded in the code they review.

- GitHub: [DevanshPandey1308](https://github.com/DevanshPandey1308)
- LinkedIn: [devanshp13](https://www.linkedin.com/in/devanshp13/)
- Email: [devanshp171@gmail.com](mailto:devanshp171@gmail.com)
