# DocDrift

**DocDrift is a GitHub App that catches documentation drift in pull requests.** It extracts supported claims from Markdown, checks them against a static index of source code, and publishes evidence-backed findings with eligible verified fix suggestions. Deterministic checks make authoritative decisions; an optional grounded LLM layer is disabled in the hosted deployment.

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

## Demo

Open the [live DocDrift dashboard](https://doc-drift-delta.vercel.app/). GitHub sign-in is required to view a workspace.

## Problem

Source code can change while its documentation stays the same. A pull request might alter a default, environment variable, route, or CLI option without updating the explanation, leaving reviewers to compare details across files.

## Solution

DocDrift extracts a bounded set of structured claims from Markdown and checks them against a static source index. Supported, unambiguous claims receive deterministic verdicts; missing or ambiguous evidence remains `unverifiable`. Arbitrary prose and dynamic runtime behavior are outside the current checker scope.

Findings include document locations and source evidence. Eligible default-value corrections can be proposed deterministically, then re-verified before publication. Optional provider-generated candidates follow the same safeguards.

## How it works

1. A maintainer signs in with GitHub and selects repositories they are authorized to monitor.
2. A supported pull request event reaches the GitHub App webhook.
3. The API verifies the signature, deduplicates the delivery, persists a run, and queues analysis.
4. The worker checks out the event's pinned commit and reads repository documents and source.
5. The core extracts supported claims, builds a static source index, and runs deterministic checks.
6. Eligible unresolved claims may reach an optional grounded LLM provider; unsupported or unsafe conclusions abstain.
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

The API handles authentication, webhook intake, persistence, and job submission. The separate worker performs analysis and GitHub publication. PostgreSQL stores application data; Valkey carries background jobs.

## Features

- **Deterministic checks** for supported Python defaults, CLI flags, environment variables, repository paths, Python versions, and static routes; numeric checks do not independently verify units. See [supported claims](docs/supported-claims.md).
- **Evidence-backed findings** include document and source locations, with conservative `unverifiable` results when evidence is insufficient.
- **GitHub pull request workflow** includes verified webhooks, private-repository checkout, asynchronous analysis, Check Runs, and summary comments.
- **Verified fix suggestions** are re-checked against the edited region, current diff, and pull request head before publication.
- **Multi-user dashboard** provides GitHub sign-in, authorized repository selection, run history, evidence, suggestion status, and maintainer feedback. See [dashboard details](docs/dashboard.md).
- **Repository controls** preview `.docdrift.yml` exclusions, claim ignores, severity, and comment limits; maintainers commit the file themselves.
- **Local tools** include the Python CLI and an optional read-only stdio MCP server. See [MCP documentation](docs/mcp.md).

## Product Showcase

**Dashboard overview** — Connected repositories, analysis activity, and feedback metrics.

![DocDrift dashboard overview showing repository navigation, analysis metrics, connected repository, and recent pull request runs](docs/images/dashboard-overview.png)

**Drift analysis** — A completed pull request run with the documentation claim, source evidence, and verified correction preview.

![DocDrift analysis for pull request 2 showing a default-value finding, its Python source evidence, and a verified correction suggestion](docs/images/drift-analysis.png)

**GitHub integration** — An existing pull request review comment shows the mismatch, evidence, verified suggestion, and passing check status.

![GitHub pull request 2 showing DocDrift mismatch evidence, a verified correction suggestion, and passing checks](docs/images/github-integration.png)

## Design decisions

- **Deterministic first:** static checks decide supported claims; the optional LLM is not the sole authority.
- **Abstain over guessing:** ambiguous or insufficient evidence produces `unverifiable`, not a confirmed defect.
- **Verify before publishing:** fixes are re-verified on the edited region and checked against the current pull request head and diff.
- **Separate API and worker:** webhook intake persists and queues work; analysis and GitHub publication run asynchronously with bounded retries.

## Technology and hosted deployment

| Part | Technology and current host |
|---|---|
| Dashboard | React 19, TypeScript, Vite, TanStack Query; Vercel |
| API | Python 3.12+, FastAPI, Pydantic, Uvicorn; Northflank |
| Worker | ARQ and Python; separate Northflank service |
| Analysis | Python AST, Markdown-It, deterministic checker registry |
| Database and queue | PostgreSQL on Northflank; TLS-enabled Valkey on Aiven |
| GitHub | GitHub App webhooks, OAuth, Checks, and review APIs |
| Optional LLM | Anthropic or local Ollama; experimental and disabled in the hosted deployment |
| Quality | pytest, Ruff, mypy, Vitest, ESLint, TypeScript, GitHub Actions |

The hosted dashboard sends API requests through a same-origin `/api` proxy. The controlled test-repository PR exercised drift detection, verified suggestion publication, and a follow-up run with no active findings.

## Security & Reliability

- Webhook bodies are size-bounded and HMAC-SHA-256 verified; delivery handling is idempotent and worker retries are bounded.
- OAuth state is time-limited and integrity-protected. Mutating requests use CSRF validation; production cookies are secure and OAuth tokens are encrypted at rest.
- Repository and analysis access is scoped to the signed-in user's GitHub access, an active App installation, and explicit monitoring selection.
- Repository source is parsed statically, never executed. Optional provider inputs are bounded and citation-checked; fixes require verification and a current diff target.

## Repository structure

```text
apps/       API, worker, dashboard, and optional MCP server
packages/   Deterministic analysis core and CLI
benchmark/  Synthetic benchmark harness and reports
docs/       Architecture, setup, supported claims, dashboard, MCP
tests/      Python unit and integration tests
.github/    CI workflow
Dockerfile  Shared API and worker image
docker-compose.yml  Local API, worker, PostgreSQL, Redis, migrations
```

## Quick start

Install the local CLI and scan the included fixture, which intentionally has one mismatch:

```sh
python -m pip install -e ./packages/core -e ./packages/cli
docdrift check --repo tests/fixtures/env_defaults_repo --docs docs --source src
```

Expected finding (the command exits with status `1` because the fixture contains drift):

```text
FALSE docs/README.md:2 [default_value] `DOCDRIFT_WRONG` defaults to 20
  Documented default 20 differs from environment-variable default 30.
```

For Docker-backed API, worker, database, GitHub App, and dashboard setup, see [docs/setup.md](docs/setup.md).

## Testing & Benchmarks

GitHub Actions runs Python tests, Ruff, scoped Mypy, migrations, synthetic benchmark and baseline checks, a repository dogfood scan, and dashboard lint, typecheck, and unit tests.

| Seed 1337 synthetic run | Result |
|---|---:|
| Repositories | 60 |
| Labeled statements | 1,080 |
| Precision | 1.000 |
| Recall | 0.80916 |
| F1 | 0.894515 |
| TP / FP / FN | 106 / 0 / 25 |
| Seed | 1337 |
| Engine revision | `cd859c86cc1cff4a9e37718316945cfea89af703` |

These results use generated fixtures and do not establish real-world accuracy. Recall ranged from 0.809 to 0.840 across three seeds, with no false positives across 60 simulated cases. See the [benchmark methodology](benchmark/README.md) and [evaluation reports](benchmark/results/dd011/README.md) for metric definitions and reproduction steps.

Run core and dashboard checks after installing their dependencies:

```sh
python -m pytest -q
python -m ruff check
python -m mypy packages/core/src packages/cli/src
npm --prefix apps/dashboard run lint
npm --prefix apps/dashboard run typecheck
npm --prefix apps/dashboard test -- --reporter=dot
```

## Scope and next steps

The checker covers defined Markdown phrasing and Python source patterns; it does not prove arbitrary prose or dynamic behavior. In the available live evaluation, LLM verification added no correctly resolved claims and remains optional. The real-world review packet has not established human-labeled precision or recall.

Next steps are evaluation on independently labeled repositories, broader claim patterns backed by regression tests, and richer private-repository diff handling.

## Author

**Devansh Pandey** — creator of DocDrift, building tools that help teams keep technical documentation grounded in code.

- GitHub: [DevanshPandey1308](https://github.com/DevanshPandey1308)
- LinkedIn: [devanshp13](https://www.linkedin.com/in/devanshp13/)
- Email: [devanshp171@gmail.com](mailto:devanshp171@gmail.com)
