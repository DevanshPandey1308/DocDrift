# DocDrift

DocDrift is an evidence-driven detector for a narrow set of documentation claims that can be checked against repository source. The reusable Python core and CLI are deterministic and make no network or model calls. The API worker can optionally use the configured Anthropic provider for grounded prose verification and verified in-diff fix suggestions.

## Current capabilities

- Deterministic extraction of supported claims from Markdown prose and inline code, excluding fenced code blocks.
- Static Python indexing for functions, parameter kinds and literal defaults, common `argparse`, Click, and Typer declarations, FastAPI/Flask route decorators, and literal environment-variable reads.
- Checks for function parameter names, defaults, recognized CLI flags and routes, environment-variable reads, repository-relative file paths, and a narrow Python version metadata form.
- Structured findings with stable verdict strings, document locations, actual source snippets, and syntax/read errors.
- Exact-name impact index for selecting claims linked to changed, statically indexed Python symbols.

Unsupported patterns are skipped by extraction. Recognized but ambiguous patterns abstain as `unverifiable`. A positive environment-variable finding proves only that a recognized read exists; it does not establish that the variable is required or describe runtime behavior.

Route checks support direct, statically constructed FastAPI and Flask apps with literal paths and methods. Router and blueprint declarations abstain when mounting/prefix resolution is uncertain. Click/Typer support is limited to common static command decorators and declarations. Function signatures compare the complete ordered parameter-name list; claims that assert optionality or calling convention abstain unless expressed as a separate supported default claim.

## Install and develop

Requires Python 3.12 or newer. From the repository root, install the two local packages in editable mode:

```powershell
python -m pip install -e .\packages\core -e .\packages\cli
```

For core and CLI development checks, install `.[dev]` from the root with `python -m pip install -e ".[dev]"`. For API/worker development and the full test suite, install `.[api,dev]` as described in [API and worker setup](#api-and-worker-setup). The core uses `markdown-it-py` to parse candidate documents during in-memory fix re-verification; the CLI otherwise has no third-party runtime dependencies. `docdrift.py` is a source-checkout launcher that works without installation.

## CLI

```powershell
docdrift check --repo .
docdrift check --repo . --docs docs --source packages --format json
python .\docdrift.py check --repo . --docs docs --source packages
```

Repeat `--docs` or `--source` to configure several scopes. Defaults scan the repository root. JSON output has `schema_version`, `findings`, and `errors`; model fields are stable and enum values are lowercase strings.

## MCP server

Install the optional MCP integration with `python -m pip install -e ".[mcp]"`, then configure your MCP client to launch `docdrift-mcp` over stdio. It exposes local deterministic repository checks and bounded finding/evidence inspection; it does not require the API infrastructure or Anthropic credentials. See [Local MCP server](docs/mcp.md) for the tool schemas, safety limits, and client configuration example.

## API and worker setup

From the repository root, create a virtual environment if needed and install the API, worker, and development dependencies:

```powershell
if (-not (Test-Path .venv\Scripts\python.exe)) { py -3 -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -e ".[api,dev]"
```

The API and worker read configuration from environment variables. `DOCDRIFT_API_TITLE` (default `DocDrift API`) and `DOCDRIFT_API_VERSION` (default `0.1.0`) configure API metadata. `DOCDRIFT_GITHUB_WEBHOOK_SECRET`, `DOCDRIFT_DATABASE_URL`, and `DOCDRIFT_REDIS_URL` are required for pull-request intake and processing; app import and `GET /health` do not require GitHub credentials. `GET /ready` additionally checks PostgreSQL and Redis and returns 503 when either is unavailable. Check Run publishing additionally requires `DOCDRIFT_GITHUB_APP_ID` and a GitHub App private key. Supply the key as `DOCDRIFT_GITHUB_APP_PRIVATE_KEY` PEM text (real or literal `\n` newlines, optionally surrounded by one matching quote pair, CRLF/CR line endings, or a single line with spaces) or set `DOCDRIFT_GITHUB_APP_PRIVATE_KEY_PATH` to a UTF-8 PEM file; the path takes precedence. Dashboard sign-in requires `DOCDRIFT_GITHUB_OAUTH_CLIENT_ID`, `DOCDRIFT_GITHUB_OAUTH_CLIENT_SECRET`, and `DOCDRIFT_SESSION_ENCRYPTION_KEY` (a Fernet key generated with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`). Set `DOCDRIFT_GITHUB_OAUTH_REDIRECT_URI` to the registered HTTPS callback. For local HTTP development only, set `DOCDRIFT_DASHBOARD_COOKIE_SECURE=false`; production must use HTTPS and secure cookies. Set `DOCDRIFT_ENVIRONMENT=production` to fail startup for missing production credentials or insecure dashboard URLs/cookies. Keep all secrets in a secret store or environment, never in source control. Use an async PostgreSQL URL such as `postgresql+asyncpg://user:password@localhost:5432/docdrift`; common `postgresql://` URLs are adapted to asyncpg. Redis accepts `redis://` and TLS `rediss://` URLs.

Grounded verification and candidate-fix proposals are opt-in in the worker. The default provider remains Anthropic: install the optional SDK with `python -m pip install -e ".[api,llm,dev]"`, set `DOCDRIFT_LLM_ENABLED=true`, `DOCDRIFT_LLM_PROVIDER=anthropic`, `ANTHROPIC_API_KEY`, `DOCDRIFT_ANTHROPIC_VERIFICATION_MODEL`, and `DOCDRIFT_ANTHROPIC_FIX_MODEL`. A free local alternative is `DOCDRIFT_LLM_PROVIDER=ollama` with `DOCDRIFT_OLLAMA_MODEL` and `DOCDRIFT_OLLAMA_BASE_URL`; it uses Ollama's local `/api/chat` structured-output endpoint and requires no provider key. Ollama is not included or downloaded by DocDrift. For Docker Desktop, the endpoint is typically `http://host.docker.internal:11434`; Ollama must be reachable from the worker, and its unauthenticated local endpoint must not be exposed publicly. `DOCDRIFT_LLM_ENABLED` defaults to false and there is no fallback from one provider to another. Provider/model settings and `DOCDRIFT_LLM_TIMEOUT_SECONDS` (20 by default, maximum 60) are bounded; `DOCDRIFT_LLM_RUN_TOKEN_BUDGET` defaults to 20,000 provider-reported tokens per run. Provider responses use structured JSON and still pass through the existing citation validator, trusted source-evidence gate, edited-region re-verification, delivery planner, and publisher checks. Request caching and the token budget are scoped to one worker run. Local Ollama token counts are model token counts; they do not imply hosted billing.

For a disposable local integration environment, first start Docker Desktop and confirm its daemon is ready:

```powershell
docker info
```

For a managed local stack, see [Run with Docker Compose](#run-with-docker-compose). The following manual-container option remains available for disposable integration testing. Start these containers in separate PowerShell windows. They bind only to loopback, have no persistent volumes, and are removed when stopped. The PostgreSQL container uses trust authentication only for this isolated local test instance; do not reuse this configuration for a shared or production service.

```powershell
docker run --rm --name docdrift-postgres -p 127.0.0.1:5432:5432 -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_USER=docdrift -e POSTGRES_DB=docdrift postgres:16
```

```powershell
docker run --rm --name docdrift-redis -p 127.0.0.1:6379:6379 redis:7-alpine
```

In the PowerShell window used for migrations and tests, verify both services, configure the disposable database/queue URLs, and generate a local webhook secret:

```powershell
docker exec docdrift-postgres pg_isready -U docdrift -d docdrift
docker exec docdrift-redis redis-cli ping
$env:DOCDRIFT_DATABASE_URL = "postgresql+asyncpg://docdrift@127.0.0.1:5432/docdrift"
$env:DOCDRIFT_TEST_DATABASE_URL = $env:DOCDRIFT_DATABASE_URL
$env:DOCDRIFT_REDIS_URL = "redis://127.0.0.1:6379/0"
$env:DOCDRIFT_GITHUB_WEBHOOK_SECRET = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
```

Run migrations only against this fresh disposable database (or another database explicitly dedicated to DocDrift testing). The command applies all revisions through `head`; `current` verifies the applied revision:

```powershell
.\.venv\Scripts\alembic.exe -c .\apps\api\alembic.ini upgrade head
.\.venv\Scripts\alembic.exe -c .\apps\api\alembic.ini current
```

The PostgreSQL integration tests use unique test records and clean them up. Run the full test suite, including those tests, with:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -rs
```

The current test suite has PostgreSQL integration coverage but no live Redis/ARQ integration test; queue behavior in the unit suite uses mocks. The Redis `PING` above confirms service availability only, not a live queue/worker run.

The schema stores GitHub installations, repositories, PR runs, webhook delivery metadata, and deterministic analysis findings with their claim locations and JSON evidence. `awaiting_analysis` remains as a legacy state; successful deterministic scans now transition runs from `pending` through `running` to `completed`. A distinct delivery for an existing `(repository, PR number, head SHA)` reuses that run. No raw webhook body, signature, or secret is persisted. When a valid pull-request event omits its installation object, the repository is stored without an installation association until one is known.

Start the local server with:

```powershell
.\.venv\Scripts\uvicorn.exe docdrift_api.main:app --reload
```

In another terminal with the same environment variables, start the ARQ worker:

```powershell
.\.venv\Scripts\python.exe -m docdrift_worker.worker
```

Set the same `DOCDRIFT_DATABASE_URL`, `DOCDRIFT_REDIS_URL`, and `DOCDRIFT_GITHUB_WEBHOOK_SECRET` values in each shell that runs the API or worker. For GitHub Check Run and summary publication, also set `DOCDRIFT_GITHUB_APP_ID` and `DOCDRIFT_GITHUB_APP_PRIVATE_KEY` in the worker shell. Those App credentials are not needed for local health checks or the PostgreSQL persistence tests.

`GET /health` returns JSON with `status`, `service`, and `version` and does not require a webhook secret. Check it while the server is running:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
```

`POST /webhooks/github` requires `X-Hub-Signature-256`, `X-GitHub-Event`, and `X-GitHub-Delivery`. Signatures use GitHub's `sha256=<hex HMAC-SHA256>` format over the exact request bytes. Only `pull_request` events are persisted; other validly signed event types return `200` with `status: "ignored"`.

To send a correctly signed local request from PowerShell while the server is running:

```powershell
$body = [Text.Encoding]::UTF8.GetBytes('{"action":"opened","repository":{"id":42,"full_name":"owner/project"},"pull_request":{"number":3,"head":{"sha":"abc123"}}}')
$hmac = [Security.Cryptography.HMACSHA256]::new([Text.Encoding]::UTF8.GetBytes($env:DOCDRIFT_GITHUB_WEBHOOK_SECRET))
$signature = 'sha256=' + [Convert]::ToHexString($hmac.ComputeHash($body)).ToLowerInvariant()
$headers = @{
  'X-Hub-Signature-256' = $signature
  'X-GitHub-Event' = 'pull_request'
  'X-GitHub-Delivery' = [guid]::NewGuid().ToString()
}
Invoke-RestMethod -Uri http://127.0.0.1:8000/webhooks/github -Method Post -Headers $headers -ContentType 'application/json' -Body $body
$hmac.Dispose()
```

Responses are `202` only after the delivery and run are persisted and the job is queued, `200` for an already-recorded delivery or ignored event, `400` for invalid headers or payloads, `401` for an invalid signature, and `503` when required configuration, persistence, or Redis publication is unavailable. If Redis publication fails after persistence, retrying that webhook finds the existing run and safely retries publication. ARQ job IDs use `docdrift:run:<run_id>`; ARQ suppresses duplicate active/recent IDs, and the worker's state check keeps repeated executions safe. ARQ may execute jobs more than once; successful job results are retained for one hour. The worker allows up to three attempts with deferred retries and uses a 30-second timeout.

The worker preserves the webhook's pinned 40-character PR head SHA and runs the deterministic `docdrift_core` scan without executing repository code. Public repositories use a temporary detached Git checkout with bounded operations and disabled credential helpers. Private repositories use a repository-scoped GitHub App token for an in-process archive/diff request; credentials are not passed to Git or written into checkout files. Archive paths, links, entry counts and expanded sizes are validated, and temporary files are removed after analysis. Private repository scans currently use the conservative full source scan; if the exact PR diff cannot be confirmed, inline suggestions are disabled.

PR runs retain the webhook's base SHA when available. The worker maps addition-only Python diffs to exact indexed function, default, flag, environment-variable, and route claims. It falls back to the full deterministic scan when the base is unavailable, old lines are deleted or modified, documentation or unsupported files change, source paths are not indexed, or no exact claim mapping is found. This conservative fallback keeps uncertain impact from omitting findings. Findings are replaced transactionally before a run is marked `completed`.

Repositories may add a safe, versioned `.docdrift.yml` to exclude known noise. The supported subset is:

```yaml
version: 1
docs:
  exclude:
    - "docs/changelog.md"
    - "docs/legacy/**"
findings:
  ignore:
    - claim_id: "0123456789abcdef"
      reason: "Generated reference page; reviewed separately."
severity:
  inline_min: breaking
  max_inline_comments: 5
```

`docs.exclude` and `source.exclude` use repository-relative glob patterns. Source exclusions keep matching files out of the source evidence index; they do not remove files from GitHub or from the pinned checkout. `findings.ignore` matches an exact stable claim ID and requires a reason. Markdown also supports the exact standalone comment `<!-- docdrift-ignore -->`: it applies only to claims on the immediately following physical line in that same Markdown file. It does not cross a blank line, apply to a whole section, or suppress other files; no reason is required because the marker itself is recorded as the ignore reason. Other HTML comments and malformed variants have no ignore effect. Marker-ignored findings remain persisted and visible in reporting. Explicit claim-ID ignores take precedence over document patterns, which take precedence over the marker reason. The parser accepts the documented two-space block lists and JSON-style double-quoted flow lists; it rejects other YAML constructs, unknown keys, malformed input, absolute or parent-traversing paths, duplicate keys, and unsupported versions rather than silently disabling configuration. This strict subset has no tags, aliases, or executable YAML features. Excluded findings are retained in persistence with their reason. The Check Run shows them separately, omits their annotations and active verdict counts, and concludes `neutral` when exclusions are the only otherwise-clean result; any remaining false finding still concludes `failure`.

`severity.inline_min` accepts `breaking`, `misleading`, or `cosmetic` (default `breaking`); `severity.max_inline_comments` accepts an integer from 0 through 50 (default `5`). Current deterministic finding types map verified false function signature, CLI flag, environment variable, route, file path, and Python version claims to `breaking`, and default-value mismatches to `misleading`. Unverifiable and ignored findings are never classified as active failures. Findings are ordered by severity, count of distinct valid source evidence records, then stable document location. There is no confidence value in the current finding model, so evidence count is a deterministic ranking proxy rather than a calibrated probability.

For GitHub reporting, create a GitHub App and install it on each target repository. Grant `Checks: Read and write` and `Pull requests: Read and write`; GitHub's default `Metadata: Read-only` permission is also required. Private-repository analysis additionally requests `Contents: Read-only`. The worker mints a repository-scoped short-lived token with read-only contents/pull-request permissions for checkout, and requests narrow write permissions only for Check Runs or PR comments. The webhook's installation ID and repository ID scope each token to that repository. Set `DOCDRIFT_GITHUB_APP_ID` and `DOCDRIFT_GITHUB_APP_PRIVATE_KEY` in the worker environment. Without this configuration, analysis still completes and persists normally, while the separate run publication status becomes `failed` with a safe configuration diagnostic. No private key or token is logged or stored.

Each completed run creates or updates a Check Run for its exact analyzed head SHA, using a stable run-and-SHA external ID to find/reuse the same Check Run on retries. It also creates or edits one PR summary comment marked `<!-- docdrift-summary:v1 -->`; lookup is scoped to the repository and PR, and a PostgreSQL advisory lock serializes concurrent updates. An older run is skipped if a newer head is already persisted. Before retrying annotation batches, the worker reads the Check Run's existing annotations and sends only missing ones. Active false findings conclude `failure`; active unverifiable findings or exclusions with no active false findings conclude `neutral`; a clean scan concludes `success`. False findings with safe repository-relative documentation paths and valid line numbers receive annotations, sent in batches of at most 50; ignored findings do not receive annotations and remain visible in both summaries. Publishing has a separate persisted status and bounded retry handling, so GitHub failures do not change a completed analysis to failed.

The summary groups findings by severity and verdict and retains findings that exceed any inline budget. Inline review comments are published only for active, deterministic `false` findings with valid source evidence whose exact Markdown claim line was added in the pinned base-to-head diff. A verified suggestion may be included only after full edited-region verification and planner approval. Changed or added lines qualify; unchanged context lines and deleted lines do not. The worker parses a no-renames unified diff and stores a line anchor only when it is unambiguous; GitHub receives the changed file path, new-side line, `RIGHT` side, and analyzed head commit. Immediately before publication, the worker checks that the PR remains open and that both its head and base still match the analyzed run. `severity.inline_min` and `severity.max_inline_comments` bound publication; ignored, low-ranked, over-budget, unchanged-line, unsupported, or unmappable findings stay in the Check Run and summary. Rejected review positions are skipped with the same fallbacks. Stable hidden identities let retries update an existing DocDrift review comment rather than duplicate it. Successfully published verified suggestions are now recorded with a stable patch fingerprint and GitHub comment ID. `/health` is a liveness response; `/ready` checks PostgreSQL and Redis and returns 503 when either dependency is unavailable. Unit tests use local Git repositories and mocked GitHub responses without external GitHub requests. Optional PostgreSQL integration tests use `DOCDRIFT_TEST_DATABASE_URL`; migrate a dedicated test database before running them.

Example text finding:

```text
FALSE docs/guide.md:5 [default_value] The default retries is 3.
  Documented default 3 differs from source default 2.
  source src/api.py:5: def create_user(name, email, timeout=30, *, retries=2):
```

## Grammar, verdicts, and exit codes

The supported claim grammar is intentionally small; see [docs/supported-claims.md](docs/supported-claims.md). `true` means static evidence supports the claim, `false` means sufficient evidence contradicts it, and `unverifiable` means the engine cannot safely decide. Unverifiable is not reported as a confirmed defect.

- `0`: no verified drift and no source/configuration errors (including scans with only unverifiable claims).
- `1`: at least one supported claim has a `false` verdict.
- `2`: invalid repository/scope or source analysis errors.

Syntax errors are included in JSON and printed to stderr in text mode. They produce exit code 2, even when findings are also returned.

## Run with Docker Compose

Requires Docker Desktop with its Linux container engine running. Copy `.env.example` to `.env`, replace the required placeholders, create `secrets/`, and place the GitHub App PEM at `secrets/github-app.pem`:

```powershell
Copy-Item .env.example .env
New-Item -ItemType Directory -Force secrets
# Copy your GitHub App private-key PEM to secrets\github-app.pem.
docker compose up --build
```

Compose starts PostgreSQL 16 with a named local volume, Redis 7, and a one-shot migration service. The migration command is `python -m alembic -c apps/api/alembic.ini upgrade head`; the API and worker start only after it succeeds. PostgreSQL uses trust authentication on the private Compose network and is not published to the host. The API binds to `127.0.0.1:8000` on the host. Check process liveness at `http://127.0.0.1:8000/health` and database/queue readiness at `http://127.0.0.1:8000/ready`.

For deployment preparation, production configuration, same-origin dashboard proxying, free-tier limitations, backups, and remaining launch gates, see [Production readiness](docs/production-readiness.md). The example Vercel rewrite requires the API hostname to be replaced before deployment. Do not deploy until active credentials that were included in any shared archive have been rotated.

The smoke script sends one signed pull-request webhook. In a separate PowerShell window, set `DOCDRIFT_GITHUB_WEBHOOK_SECRET` to the same local value in `.env`, then provide IDs and commit SHAs for a repository and pull request that exist in your test GitHub App installation:

```powershell
$env:DOCDRIFT_GITHUB_WEBHOOK_SECRET = "<same local value as in .env>"
python .\scripts\smoke_webhook.py --api-url http://127.0.0.1:8000 --repo owner/name --pr 1 --head-sha <40-character-head-sha> --base-sha <40-character-base-sha> --installation-id 123 --repository-id 456
```

The script prints the HTTP status, response body, and elapsed time; it never prints the webhook secret. The workflow at [.github/workflows/ci.yml](.github/workflows/ci.yml) runs Python checks, the synthetic benchmark, a repository dogfood scan, and dashboard validation.

## Synthetic benchmark (DD-011)

The deterministic CLI benchmark uses 60 generated repositories (one simulated
PR per repository) per seed. These are reproducible synthetic results, not
human-labeled real-repository accuracy.

| Seed | TP | FP | FN | TN | Precision | Recall | F1 | High-severity precision / recall |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1337 | 106 | 0 | 25 | 547 | 1.000 | 0.809 | 0.895 | 1.000 / 0.897 |
| 2024 | 126 | 0 | 24 | 532 | 1.000 | 0.840 | 0.913 | 1.000 / 0.973 |
| 8675309 | 130 | 0 | 25 | 525 | 1.000 | 0.839 | 0.912 | 1.000 / 0.938 |

The overall synthetic precision/recall numbers exceed the blueprint's numeric
targets. Per-type default-value recall is lower (0.714–0.733) because the
benchmark includes intentionally unsupported prose and paraphrases; path
recall also varies because unanchored directory deletion is conservatively
unverifiable. Primary and cross-seed reports include per-claim-type results,
abstention counts, provenance hashes and measured local CLI runtime under
[benchmark/results/dd011](benchmark/results/dd011/), with the discrepancy and
limitations reconciled in its [evaluation note](benchmark/results/dd011/README.md).

Reproduce from the repository root (PowerShell):

```powershell
$env:PYTHONPATH = ".;apps/api/src;packages/core/src;packages/cli/src;apps/mcp/src"
$seed = 1337
$dataset = "benchmark/datasets/synthetic"
$out = "benchmark/results/latest"
python -m benchmark.harness generate --seed $seed --repos 60 --dataset-root $dataset
python -m benchmark.harness run --seed $seed --repos 60 --dataset-root $dataset --out $out
python -m benchmark.harness check --baseline benchmark/baseline.json --tolerance 0.02 --out $out
```

The overall synthetic scores meet the blueprint's numeric precision/recall
goals on these generated cases only. They do not satisfy its
separate evidence requirement: an approximately 200-claim hand-labeled gold
set and a mined real-repository evaluation are still outstanding. Do not use
these numbers as production accuracy, live PR latency, or real-world false
positive rates. Metric definitions, generator version, limitations, and the
seed-specific Markdown/JSON/CSV artifacts are documented in
[benchmark/README.md](benchmark/README.md).

DD-012 has prepared a pinned, 100-item review packet from the 12 available
local open-source clones. Its historical candidates and current false findings
are still unlabeled, so real-world precision/recall and the blueprint's
approximately 200-claim gold-set targets remain unmeasured. The packet and
machine-readable status are at [benchmark/results/dd012](benchmark/results/dd012/);
see [the real-benchmark review instructions](benchmark/real/REVIEW.md) before
assigning labels. One GitHub connectivity probe failed at DNS resolution, so
the configured corpus was not expanded.

## Tests and quality checks

Run the full test suite after installing `.[api,dev]` with:

```powershell
$env:PYTHONPATH = "apps/api/src;packages/core/src;packages/cli/src"
python -m unittest discover -s tests -v
```

Optional development tools are pytest, Ruff, and mypy. Their configuration is in `pyproject.toml`; install them with the `dev` extra before running `pytest`, `ruff check .`, or `mypy packages`.

## Architecture and limitations

The dependency direction is CLI adapter → core. The core has no CLI, web, GitHub, or infrastructure dependencies. Source indexing uses `ast.parse` and safe literal parsing only. Paths are resolved within the repository root. No source code or documentation examples are executed.

Current limitations include a limited Markdown grammar, top-level/module-name ambiguity for same-named functions, literal-only static resolution, `argparse`-focused CLI recognition, and no general Python version range parser. Impact selection currently uses exact static names and narrows only addition-only Python diffs; other changes use a full scan. The `.docdrift.yml` support is intentionally limited to document path exclusions and exact claim-ID ignores. Click and Typer declarations, overloaded/dynamic semantics, and arbitrary prose are not supported. LLM verification remains subject to bounded indexed evidence and strict citation/sufficiency checks. Fix suggestions are only possible when every claim in the edited region verifies true and the existing in-diff publisher guards pass. Synthetic benchmark results are now available; real-repository precision and recall remain unmeasured.

Future milestones may add broader checker coverage, changed-symbol selection using Git diffs, the hand-labeled and mined real-repository benchmark sets, and hosted adapters. They are not implemented in this phase.

### Feedback capture status

Migrations `0008_feedback_events` through `0013_explicit_repository_connections` store explicit
`fix_accepted`, `fix_rejected`, and `false_positive` events with finding/run/repository
integrity constraints, idempotency keys, GitHub OAuth sessions, exact successfully published
suggestion identities, and exact suggestion association for feedback decisions. Apply them to a dedicated DocDrift database with
`.\.venv\Scripts\alembic.exe -c .\apps\api\alembic.ini upgrade head`. Internal persistence
and retrieval routes are available after GitHub OAuth sign-in: `GET /auth/github/login`,
`GET /auth/session`, `GET /repositories`, `GET /repositories/{id}/runs`, `GET /runs/{id}`,
`POST /suggestions/{id}/feedback`, `POST /findings/{id}/feedback`, `GET /runs/{id}/feedback`,
`GET /findings/{id}/feedback`, and `GET /repositories/{id}/feedback/metrics`. Feedback POSTs
require the `docdrift_csrf` cookie value in `X-CSRF-Token` and a JSON body such as
`{"category":"fix_accepted","idempotency_key":"review-123","reason":"Applied"}`.
The session cookie is HttpOnly; OAuth access tokens are encrypted at rest and repository
access is rechecked against GitHub for each request. `GET /repositories` lists only repositories
the signed-in user explicitly connected for monitoring. On the Repositories page, `POST /repositories/sync`
refreshes repository availability using the signed-in user's OAuth token and a server-generated
GitHub App JWT. It mints short-lived installation tokens to list App inventories and intersects
those with repositories visible to that user. Synchronization only imports availability; it never
enables monitoring automatically. `GET /repositories/available` returns that intersection and each
repository's current selection state. `PUT /repositories/connections` atomically replaces the
user's selection with authorized database repository IDs, and `DELETE /repositories/{id}/connection`
disconnects one repository. Both write routes require the existing session and CSRF token.
Installation IDs are discovered server-side; the browser cannot select one. The database upserts
by GitHub's stable repository ID and updates renamed repository names. Dashboard results require
both a current App installation inventory, the user's explicit monitoring selection, and live
GitHub access for the signed-in user. Historical runs and feedback remain stored after disconnect;
they are no longer visible to a user who has disconnected or lost GitHub access. For a repository
selected by multiple users, one active selection is sufficient to process its supported PR events;
each user's dashboard access remains independently authorized. Disconnecting one user does not
disable another user's selection.
Configure `DOCDRIFT_GITHUB_APP_ID`, `DOCDRIFT_GITHUB_APP_SLUG`, and
`DOCDRIFT_GITHUB_APP_PRIVATE_KEY` in the API environment; the App ID and key are also required
by the worker. The slug is public app configuration, not a secret. After OAuth login, the
dashboard automatically calls `POST /repositories/sync` once for that authenticated user and
refreshes repository availability. The Connect / manage repositories action opens a selection dialog
with search, visibility filters, and selection controls. Users can also disconnect one repository
or replace their complete selection. A connection monitors supported pull-request events; it does
not trigger an immediate full scan. The separate Manage GitHub App access action links to
`https://github.com/apps/<slug>/installations/new`, where GitHub allows the user to select all
repositories or only selected repositories. Configure the GitHub App Setup URL to the deployed
dashboard's `/repositories` route and enable redirect on update. GitHub then returns the browser
after installation changes. Leave “Request user authorization (OAuth) during installation” off
so GitHub uses the Setup URL; users authorize the App separately through Continue with GitHub.
DocDrift ignores any installation ID in the URL and rediscovers access using the current user
session and server-side App credentials. Enable the GitHub App's `Pull request`, `Installation`,
and `Installation repositories` webhook events. Signed installation removal and suspension events
detach current App access without deleting repository history; the next valid sync can restore
availability. Migration `0013_explicit_repository_connections` adds a user-to-repository selection
table and intentionally does not backfill old App-authorized repositories as monitored.
Synchronization failures return an error and do not display a connected/success state; retrying
the request is safe. The sync endpoint requires the existing session and CSRF token. GitHub events still do not reliably prove
per-suggestion acceptance. Acceptance rate uses each suggestion's latest decision: accepted / (accepted + rejected).
Repeated decisions do not increase unique-suggestion counts, while later choices update the
current outcome and remain in append-only history. Pending suggestions are excluded; false
positives count once per finding and do not affect the rate. A repository with no decided
suggestions has an unknown (`null`) rate. See
[`docs/architecture.md`](docs/architecture.md#explicit-feedback-persistence) for the trust
boundaries and dashboard prerequisites.

For local GitHub App user authorization, use the GitHub App's Client ID and Client secret
for `DOCDRIFT_GITHUB_OAUTH_CLIENT_ID` and `DOCDRIFT_GITHUB_OAUTH_CLIENT_SECRET`, with callback
`http://localhost:8000/auth/github/callback`,
set the three OAuth/encryption variables above, and set `DOCDRIFT_DASHBOARD_COOKIE_SECURE=false`
for localhost HTTP. Set `DOCDRIFT_DASHBOARD_ORIGIN` to the exact dashboard web origin (default
`http://localhost:5173`); the API grants credentialed CORS only to that origin and redirects OAuth
back to it. In production, set this to the dashboard's HTTPS origin, register the exact HTTPS callback, keep secure cookies enabled,
and use a dedicated encryption key from the deployment secret store. The authorization request
does not ask for classic OAuth scopes: GitHub App user tokens are bounded by the App's configured
permissions and the signed-in user's access. Installation discovery uses GitHub's user-scoped
`GET /user/installations` endpoint, then checks repository access against the authenticated user
and the App installation before each protected dashboard read or feedback write.

The React dashboard setup, API type generation, local development commands, and mock-test limits
are documented in [`docs/dashboard.md`](docs/dashboard.md).
