# Production readiness and deployment preparation

This document describes a deployment shape and the controls currently enforced by DocDrift. It is preparation only; no hosted resources are configured or deployed by this repository.

## Readiness status and security gate

Before deployment, verify in the relevant provider consoles that every active credential that appeared in a shared archive has been rotated and old values revoked. This includes the GitHub App private key, webhook secret, GitHub OAuth client secret, hosted database and Valkey credentials, and any optional model key that was present. The application does not rotate credentials automatically. Rotate the session-encryption key only with a planned logout/session invalidation because existing encrypted OAuth tokens cannot be read with a replacement key.

Production settings are opt-in with `DOCDRIFT_ENVIRONMENT=production`. Startup then requires the database, queue, webhook secret, GitHub App credentials, OAuth credentials, and a valid Fernet key; it also requires HTTPS callback/origin values, secure cookies, and a webhook secret of at least 32 characters. Errors name missing settings only and never print supplied values. Keep `DOCDRIFT_LLM_ENABLED=false` unless the organization explicitly authorizes a provider and budget.

Use externally managed connection strings with TLS and certificate verification. Production validation requires external PostgreSQL URLs to include `sslmode=verify-ca` or `verify-full`; `localhost`, Compose service names, and Railway private hostnames are treated as private networks. `DOCDRIFT_REDIS_URL` accepts `rediss://` and Aiven's TLS `valkeys://` scheme; plaintext Redis is allowed only for local/Compose or Railway private service hosts. For TLS Redis/Valkey, DocDrift requires certificate and hostname verification. Do not expose PostgreSQL or Valkey ports publicly. Restrict database roles and network access to the API, worker, and migration process.

## Suggested small deployment topology

- Static React dashboard on Vercel, with `VITE_API_BASE_URL=/api` set before its build.
- FastAPI API and ARQ worker as separate Railway services built from the repository Dockerfile. The Docker image defaults to an API command that honors Railway's injected `PORT`; set the worker service start command to `python -m docdrift_worker.worker`.
- PostgreSQL and a Redis-compatible Valkey service managed separately, with TLS and provider backups enabled.
- Run `python -m alembic -c apps/api/alembic.ini upgrade head` as a one-off/release step before routing traffic to an API release. Do not run migrations independently in every API or worker replica.
- Set the GitHub OAuth callback URL to `https://<dashboard-domain>/api/auth/github/callback`; set `DOCDRIFT_DASHBOARD_ORIGIN` to the dashboard origin. Set `DOCDRIFT_GITHUB_OAUTH_REDIRECT_URI` to that exact callback URL. The Vercel rewrite proxies `/api/*` to the API origin so the browser sees one origin and `SameSite=Lax` secure cookies work without third-party-cookie assumptions.
- In `apps/dashboard/vercel.json`, replace the example API host with the actual API service hostname before creating a Vercel deployment. Do not place credentials in this file.
- Put every value in `.env.production.example` into the provider's secret manager. Do not upload `.env` or a PEM file into the frontend project.
- Keep dashboard and API origins exact. Credentialed CORS remains limited to the configured dashboard origin; the proxy path is same-origin for browser calls.
- Set the Railway API health check path to `/ready`. The worker has no HTTP health route; monitor its process state, startup/shutdown logs, and queue metrics. The migration step needs only `DOCDRIFT_DATABASE_URL`.
- For Neon, use the async PostgreSQL URL with `sslmode=verify-full`; the application checks this mode for external production hosts. For Aiven Valkey, use a `rediss://` URL with certificate and hostname verification. Do not disable TLS verification.
- In Vercel, set the project root to `apps/dashboard` and `VITE_API_BASE_URL=/api`. Replace the sample API host in the rewrite only after an API domain exists. The GitHub OAuth callback is `https://<dashboard-domain>/api/auth/github/callback`; the GitHub App webhook URL is `https://<api-domain>/webhooks/github`.

The OAuth state cookie path follows the configured callback path. This supports the `/api` proxy prefix while keeping the short-lived, HttpOnly state cookie scoped to the OAuth callback path.

## Request and worker safety

GitHub webhook requests must pass the existing SHA-256 HMAC check before parsing and persistence. The API now rejects bodies over 25 MB and enforces that limit while streaming, even when `Content-Length` is absent or inaccurate. Keep any provider edge protection compatible with GitHub webhook delivery and retries; do not add an IP-only allow list unless GitHub's published webhook IP list is maintained automatically.

The API does not implement a distributed request-rate limiter. An in-process per-IP limiter would be inconsistent across replicas and unsafe behind a proxy unless the trusted client-IP chain were configured. Before public deployment, configure a managed edge/WAF policy for dashboard authentication and general abuse; give signed GitHub webhook traffic a limit high enough for normal bursts and GitHub redelivery. Do not trust arbitrary `X-Forwarded-For` values in application code.

`GET /health` is a process liveness response. `GET /ready` checks PostgreSQL and Redis with a two-second per-dependency timeout and returns HTTP 503 with dependency state if either is unavailable. Use `/ready` for traffic routing and retain `/health` for process liveness. The worker has a 30-second job timeout, four concurrent jobs, and three bounded attempts for classified transient failures. Provider publication retries remain separately bounded. Per-run in-memory LLM controls are cleared after terminal completion/failure and on worker shutdown; a retry retains them for its next attempt.

Private checkout is pinned to GitHub API hosts and commit SHAs, uses bounded download/diff/archive sizes, rejects unsafe archive paths and link types, and cleans temporary workspaces. Do not add repository-controlled tool execution or arbitrary URL fetches to claim verification. Claim text and repository content are untrusted prompt input; preserve the existing bounded snippets, evidence-reference validation, structured output, abstention, and deterministic-first rules.

The default inline-comment budget, ignore rules, stale-head checks, stable idempotency keys, and GitHub publication gates remain in force. Successfully building a patch is not sufficient for publication; complete edited-region re-verification and planner approval are required.

## Local Compose versus hosted services

`docker-compose.yml` is for local development. Its PostgreSQL container uses `POSTGRES_HOST_AUTH_METHOD=trust` on an unexposed private Compose network and must not be copied as a production database configuration. The migration service now receives only `DOCDRIFT_DATABASE_URL`; API and worker retain their application configuration. The API waits for migration completion and Redis health before starting.

Compose uses named local PostgreSQL storage, but a Docker volume is not a backup. For a managed PostgreSQL database, take encrypted provider snapshots and/or periodic `pg_dump` exports to a separate restricted location. Periodically restore into a new isolated database, apply/verify the expected Alembic head, and run read-only integrity checks before relying on that backup. Example manual commands (replace the placeholders locally; avoid putting passwords on the command line):

```powershell
$env:PGHOST = "<provider-host>"
$env:PGDATABASE = "<database>"
$env:PGUSER = "<restricted-backup-user>"
$env:PGSSLMODE = "require"
pg_dump --format=custom --no-owner --file="docdrift-backup.dump"

# Restore only to a separately created, empty recovery database:
$env:PGDATABASE = "<isolated-recovery-database>"
pg_restore --no-owner --exit-on-error --dbname="$env:PGDATABASE" "docdrift-backup.dump"
```

Protect and encrypt the dump at rest, restrict retention/access, and delete temporary copies after a successful restore rehearsal. Provider-specific SSL configuration may differ; follow that provider's documented driver settings.

## DD014 deployment checkpoint — 2026-12-10

This checkpoint supersedes earlier statements in this document that no hosted resources exist. It records the observed state at the end of the 2026-12-10 deployment session; it is not a production-readiness sign-off.

### Completed today

- Confirmed the local branch is `main` at `d64331a`; the four existing untracked LLM benchmark artifacts remain present and untouched. No credentials or benchmark artifacts were changed, staged, or committed in this session.
- Used a temporary, secret-safe API startup diagnostic to inspect only database URL structure. It confirmed the runtime URL was present, had a parseable scheme and hostname, had a query string, and had exactly one `sslmode` value. It also confirmed that this mode was not `verify-ca` or `verify-full`, which production startup requires.
- Restored the API's Docker runtime mode to **Default configuration** and saved it. Northflank then showed deployment `docdrift-api-64886bcf97` running on commit `d64331a` with zero restarts at 2026-12-10 17:27:59 UTC. No custom diagnostic command should remain configured.
- Confirmed the Northflank API service remains configured for the existing small Sandbox allocation (0.1 vCPU, 256 MB); no plan upgrade or paid resource was requested.

### PostgreSQL TLS failure: confirmed evidence and limits

The concrete startup failure is the application's production configuration guard: it rejects `DOCDRIFT_DATABASE_URL` unless its parsed `sslmode` is exactly `verify-ca` or `verify-full`. The safe runtime diagnostic confirmed one `sslmode` parameter exists but is not either accepted value. Thus the running process's effective value did not match the required mode, despite the owner's report that the saved provider setting contains `sslmode=verify-full`. This establishes an effective-configuration mismatch as the immediate cause; it does **not** establish which Northflank variable or substitution caused it, nor the actual disallowed value. No secret-bearing URI was printed or retrieved. The attempted follow-up comparison against the inherited add-on variable was not verified in logs. TLS verification was not disabled.

### Changes and tests today

- Northflank configuration actions: restarted dependents of the existing production secret group, temporarily set two secret-safe diagnostic CMD overrides, then selected and saved **Default configuration**. No secret values or GitHub settings were edited in this session.
- The diagnostic outputs were sanitized structural booleans/counts only. No source changes or test commands were run tonight.
- A public `/ready` request made just after the restored deployment appeared running returned an upstream connection-reset/connect error. It therefore remains unverified whether the restored image completed application startup. The latest deployment's startup logs and readiness must be checked before calling the API healthy.
- No migration, worker, Valkey, OAuth, repository-selection, webhook, hosted PR-analysis, GitHub check, findings/correction publication, dashboard-result, idle-laptop-independence, or final billing verification was completed in this session. These are pending, not passed.

### Resume point

Resume by opening Northflank **docdrift-api → Deployments**, selecting deployment `docdrift-api-64886bcf97` (commit `d64331a`), and inspecting its logs and container exit reason. First confirm its runtime command is **Default configuration**; do not re-enable a diagnostic override. If startup still fails, continue with a bounded, secret-safe diagnostic of the effective and inherited PostgreSQL URL structure, without printing either value. Establish why the effective `sslmode` differs from the saved setting before changing configuration. Then verify `/ready`, database TLS/migrations, Valkey, worker health, frontend proxy, GitHub OAuth/webhook and one genuine hosted PR workflow. Recheck free-tier resource usage/billing last. Preserve the four untracked benchmark files and do not reset or recreate data/volumes.

## DD014 deployment checkpoint — 2026-12-11

### Confirmed PostgreSQL TLS startup root cause

The Northflank PostgreSQL add-on URI already contains one query parameter, `sslmode=require`. The saved secret-group template appended `?sslmode=verify-full` to that complete URI. Northflank performs literal variable substitution rather than editing URL query parameters, so the extra `?` was concatenated into the existing query value instead of replacing `require`. Secret-safe runtime diagnostics confirmed the add-on URI had one `require` mode while the effective application URI had one mode that was neither `require` nor a verified mode. The API therefore failed the production TLS validation guard at startup. This is a URL construction/configuration interaction, not missing environment injection.

### Fix and validation

- Production settings now remove only the known exact appended `?sslmode=verify-full` suffix when it follows an existing query, then convert the provider-generated external `sslmode=require` to `sslmode=verify-full`. Other query options are preserved. Duplicate/conflicting TLS options remain rejected, and TLS certificate plus hostname verification remain enabled.
- Alembic uses the same production URL normalization before translating `sslmode` to asyncpg's `ssl` option, so migrations and API/worker startup use the same verified TLS mode.
- Added a regression test for the malformed concatenated URI and updated the Vercel infrastructure test to check the current HTTPS rewrite contract rather than an obsolete placeholder hostname.
- Focused database/configuration tests: 17 passed, 9 subtests passed. Full Python suite: 374 passed, 11 skipped, 188 subtests passed. Ruff, scoped mypy and Python compilation checks passed. The full run emitted 10 existing Starlette cookie deprecation warnings.

### Deployment state and resume point

These changes have been validated locally but must be committed and deployed before production can be considered recovered. The currently running API image is still the prior commit and the latest production startup logs report the TLS validation failure. After deployment, confirm the API reaches readiness, run migrations through the existing supported migration service, then verify worker and Valkey connectivity, OAuth/repository sync, and a hosted pull-request workflow. Do not expose the URI in diagnostics; report only parsed TLS mode and connection outcome. Preserve the four untracked LLM benchmark artifacts.

## Free-tier fit and operational limitations

Free-tier availability, quotas, terms, and idling behavior change. Recheck official plan pages before selecting providers. Checked 2026-12-10:

- [Railway Free plan](https://docs.railway.com/pricing/free-plan) is $0 with no card and includes $1 of recurring resource usage each month; the separate $5 credit is a one-time 30-day trial grant. Free workspaces can run up to three services, each limited to 1 vCPU and 0.5 GB RAM, and receive a Railway-provided HTTPS domain. Services sleep after 5–10 minutes without outbound traffic, but a queue-polling worker stays awake. [Railway container pricing](https://docs.railway.com/pricing) is $10/GB-month of RAM and $20/vCPU-month of CPU, metered by usage. The previously measured local idle memory for API and worker was about 145 MiB combined; at that memory footprint alone, an always-on pair would be roughly $1.42/month before CPU or egress. This is a directional estimate from local Docker, not a Railway bill, but it means the $1 allowance cannot be assumed to cover a continuously operating worker and API. If the allowance is exhausted, services stop; do not treat the Free plan as an always-on guarantee.
- [Neon Free](https://neon.com/blog/neon-free-plan-1-gb-per-project) currently includes 100 CU-hours and 1 GB storage per project (up to 20 GB total), 5 GB monthly public transfer, and scale-to-zero after five minutes idle. This can serve as an evaluation database, not a production durability guarantee.
- [Aiven Valkey Free](https://aiven.io/docs/products/valkey/concepts/valkey-free-tier) is available without a card but has limited capacity, no SLA, and may power off when unused. [Aiven TLS docs](https://aiven.io/docs/products/valkey/howto/manage-ssl-connectivity) confirm encrypted connections by default and that the provider connection URI uses `valkeys://`; DocDrift now accepts that scheme with hostname verification. Inactivity rules do not provide a production queue guarantee.
- [Vercel Hobby](https://vercel.com/docs/plans/hobby) is free for personal, non-commercial use. It may fit a public non-commercial portfolio demo, but not a commercial DocDrift service. Verify eligibility against the [current terms](https://vercel.com/legal/terms) before creating the project.

Therefore, the proposed Railway API/worker deployment is not verified to meet the continuous-operation requirement within the $1 allowance, despite Neon and Aiven having free tiers. Do not provision Railway under a strict zero-cost constraint unless an actual usage test and hard account spending controls prove the complete always-on workload fits without paid upgrades. Do not add a keepalive ping just to defeat sleep limits. Free providers can sleep, exhaust, or suspend services and are not an SLA.

## Validation still required before production

Local Docker verification completed 2026-12-10: Compose configuration passed; API, PostgreSQL, Redis, and worker were healthy; `/ready` returned 200; the worker recovered after a controlled restart with an empty queue; isolated migration and backup/restore exercises passed. Idle container samples were about 75 MiB API and 70 MiB worker; no workload-time sample or hosted TLS test was available. No hosted provider resources have been created, deployed, or configured. The current production deployment remains blocked on a zero-cost, always-on API/worker host and external rate limiting, backups, monitoring, and rollback policy.

Before public launch, configure an edge/WAF or other distributed rate limiter compatible with signed GitHub webhook retries; configure provider monitoring and backup retention; rehearse an application rollback alongside forward-only migrations; and verify OAuth, webhooks, TLS, and multi-user isolation on hosted services. Run a current dependency vulnerability scan and review access/retention for persisted pull-request evidence and feedback.
