# Production readiness and deployment preparation

This document describes a deployment shape and the controls currently enforced by DocDrift. It is preparation only; no hosted resources are configured or deployed by this repository.

## Readiness status and security gate

Do not deploy publicly until every active credential that appeared in a shared archive has been rotated. This includes the GitHub App private key, webhook secret, GitHub OAuth client secret, hosted database and Valkey credentials, and any optional model key that was present. Rotate the session-encryption key only with a planned logout/session invalidation because existing encrypted OAuth tokens cannot be read with a replacement key. Update each provider and its server-side secret store, then revoke old values. No credential rotation has been performed by this change.

Production settings are opt-in with `DOCDRIFT_ENVIRONMENT=production`. Startup then requires the database, queue, webhook secret, GitHub App credentials, OAuth credentials, and a valid Fernet key; it also requires HTTPS callback/origin values, secure cookies, and a webhook secret of at least 32 characters. Errors name missing settings only and never print supplied values. Keep `DOCDRIFT_LLM_ENABLED=false` unless the organization explicitly authorizes a provider and budget.

Use externally managed connection strings with TLS and certificate verification. Production validation requires external PostgreSQL URLs to include `sslmode=verify-ca` or `verify-full`; `localhost`, Compose service names, and Railway private hostnames are treated as private networks. `DOCDRIFT_REDIS_URL` accepts `rediss://`; plaintext Redis is allowed only for local/Compose or Railway private service hosts. Do not expose PostgreSQL or Valkey ports publicly. Restrict database roles and network access to the API, worker, and migration process.

## Suggested small deployment topology

- Static React dashboard on Vercel, with `VITE_API_BASE_URL=/api` set before its build.
- FastAPI API and ARQ worker as separate Railway services built from the repository Dockerfile.
- PostgreSQL and a Redis-compatible Valkey service managed separately, with TLS and provider backups enabled.
- Run `python -m alembic -c apps/api/alembic.ini upgrade head` as a one-off/release step before routing traffic to an API release. Do not run migrations independently in every API or worker replica.
- Set the GitHub OAuth callback URL to `https://<dashboard-domain>/api/auth/github/callback`; set `DOCDRIFT_DASHBOARD_ORIGIN` to the dashboard origin. Set `DOCDRIFT_GITHUB_OAUTH_REDIRECT_URI` to that exact callback URL. The Vercel rewrite proxies `/api/*` to the API origin so the browser sees one origin and `SameSite=Lax` secure cookies work without third-party-cookie assumptions.
- In `apps/dashboard/vercel.json`, replace the example API host with the actual API service hostname before creating a Vercel deployment. Do not place credentials in this file.
- Put every value in `.env.production.example` into the provider's secret manager. Do not upload `.env` or a PEM file into the frontend project.
- Keep dashboard and API origins exact. Credentialed CORS remains limited to the configured dashboard origin; the proxy path is same-origin for browser calls.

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

## Free-tier fit and operational limitations

Free-tier availability, quotas, terms, and idling behavior change. Recheck official plan pages before selecting providers:

- Railway Free currently includes $5 of monthly usage credit with no credit card, up from $1 as of 2026-12-04. It permits up to three services, each capped at 0.5 GB RAM. Free services sleep after 5–10 minutes without outbound traffic, but a worker polling a queue keeps itself awake and consumes the same finite resource allowance. DocDrift has four service roles (API, worker, PostgreSQL, Redis-compatible queue), so all four cannot be hosted in one Railway Free project. The $5 recurring allowance is distinct from Railway's one-time $5 trial credit and does not provide an always-on or production availability guarantee.
- Neon offers a PostgreSQL free tier, but compute-hours, storage, and idling limits mean it is suited to evaluation rather than a production durability promise.
- Aiven documents a free Valkey tier with limited capacity and no production SLA. Validate ARQ/Valkey compatibility and TLS connectivity against the selected service before relying on it.
- Vercel Hobby is for personal, non-commercial projects. Confirm eligibility for DocDrift's intended use; use an appropriate plan if the project is commercial.

Therefore, a no-card/no-cost configuration can support a short demo only if the account limits and resource usage fit. This deployment cannot currently be represented as continuously available production hosting: free allowances can sleep, exhaust, or be suspended, and are not an SLA. Keep the queue worker's actual idle behavior and provider billing visible; do not add a keepalive ping just to defeat sleep limits.

## Validation still required before production

The local Docker daemon was not available to this execution environment, so Docker image size, container memory/CPU, Compose startup, live PostgreSQL/Redis readiness, migration execution, TLS connections, backup restore, and hosted provider interoperability remain unverified here. Run `docker compose config -q`, then in a disposable local/test environment run migrations, verify `/health` and `/ready`, process one controlled PR, and inspect API/worker logs. Measure image size and idle/peak RSS before choosing Railway's resource tier. Run `npm run lint`, `npm run typecheck`, `npm test -- --reporter=dot`, and `npm run build` for the dashboard.

Before launch, also complete a current dependency vulnerability scan, verify GitHub App least-privilege permissions and webhook URL/signature, configure provider monitoring and backup retention, rehearse rollback, and review access/retention for persisted pull-request evidence and feedback. Automated GitHub App credential rotation and production provisioning are intentionally not part of this implementation.
