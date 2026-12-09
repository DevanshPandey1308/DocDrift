# Architecture

DocDrift is split into `docdrift-core` and thin adapters including the CLI and optional local MCP server. The core owns stable domain models, Markdown extraction, a static source index, checker registry, and the reusable analysis pipeline. Adapters parse input and render core results; they do not implement verification rules.

The pipeline discovers Markdown within explicit scopes, extracts supported claims, parses Python files using `ast.parse` without importing them, builds a source index for symbols, CLI flags, and routes, then dispatches each claim through a checker registry. Findings preserve original document text and stable IDs. Evidence snippets are read from the actual repository file at the recorded line. Source parse errors are separate structured errors.

The exact-name inverted index maps claim subjects to claim IDs for future changed-symbol selection. The initial command performs full scans. Future adapters can consume the core models without depending on CLI presentation.

`docdrift_mcp` is an optional stdio adapter over `docdrift_core.analyze`. It exposes a
full local scan, paginated structured findings, and bounded evidence lookup. Check
snapshots are held in a small in-memory cache for the server process; this adapter does
not use GitHub, persistence, Redis, or the optional LLM provider. Repository scope
validation rejects explicit traversal and symlinks resolving outside the selected root,
but it is not an operating-system filesystem sandbox. See [docs/mcp.md](mcp.md) for
installation, tool schemas, output bounds, and the generic client configuration example.

## Grounded verification contract

`docdrift_core.verification` defines provider-neutral input snippets, structured
`true`/`false`/`abstain` results, and exact citation validation. Each evidence snippet
keeps a normalized repository-relative POSIX path and one-based starting line; its opaque
reference is a stable hash of that location and exact text. A result must be a decoded
object with the exact `verdict`, `evidence_refs`, and `rationale` fields. Each citation
contains only a supplied reference and a verbatim quote; model-provided file paths and line
numbers are not accepted.

Citation matching establishes that quoted text came from the current evidence set, but it
does not establish that the text entails the claim. For that reason a `true` or `false`
result is accepted only when a trusted deterministic evidence-sufficiency gate is supplied
and approves the cited snippets. Missing, failing, or negative gates and all malformed or
unmatched output become `abstain`. The worker's gate additionally confirms that cited
snippets are exact current lines from the static source index and contain the claim subject.

`docdrift_core.llm_client` adds an asynchronous `LLMProvider` protocol and a thin client
that accepts only a `VerificationRequest` built from the existing claim and evidence
snippet types. Requests are bounded to 16 snippets, 4,000 characters per snippet and
16,000 evidence characters total. The caller supplies a timeout greater than zero and no
more than 60 seconds, plus the trusted evidence-sufficiency gate. Provider responses may
be a JSON object or JSON text; duplicate JSON keys, malformed output, provider errors and
timeouts all abstain without exposing provider exception details. Cancellation propagates.
The worker supports Anthropic's optional async SDK and Ollama's local asynchronous HTTP
chat API. Both send only the bounded claim/evidence payload, request the same structured
JSON schema, and have no tools or repository access. Ollama uses a configured HTTP(S)
endpoint and model; Docker deployments must point that endpoint at a reachable host/service
(container `localhost` is not the Windows host). Ollama is never started or downloaded by
DocDrift. Provider selection is explicit and does not fall back between providers.
Enablement remains opt-in; an unavailable or incompletely configured provider leaves the
analysis deterministic-only, and provider errors abstain. Both adapters preserve the same
run-scoped cache, timeout, token-budget accounting, evidence validator and correction
publication safeguards.

`docdrift_core.orchestration.orchestrate_verification` is an explicit opt-in adapter
for callers that have a deterministic `unverifiable` finding and already-selected
repository evidence. It preserves deterministic `true` and `false` findings without
calling the client. Only function, default-value, CLI-flag, environment-variable,
Python-version, and route claims are eligible for LLM fallback; file-path claims remain
with the deterministic repository-path checker. Requests are bounded by the client
limits, and the function does not read files or give the provider tools. A client result
is accepted only when it is the existing `VerificationResult` contract and its citations
resolve to exact supplied snippets; true/false results must come from a `GroundedLLMClient`
that applied its required trusted evidence-sufficiency gate. Accepted findings record
`grounded_llm` and `deterministic=False`; client failures, malformed results, and invalid
citations become `unverifiable`. The worker routes only eligible deterministic
`unverifiable` findings through this function; deterministic `true` and `false` results
remain authoritative.

Each worker invocation creates a run-scoped serialized call/cache boundary. Its semantic
cache key includes claim, evidence, configured model, prompt version, and response schema.
The configured per-run token budget reserves a conservative UTF-8 request-size upper bound
plus the fixed output-token cap before each provider operation, then tracks actual
provider-reported input/output tokens after responses.
Usage summaries (calls, failures, token counts, and configured budget) are persisted on the
run by migration `0007_llm_usage`. The cache is in memory for that run and survives ARQ
retries handled by the same worker process, but is not shared across worker restarts. No
currency costs or monthly repository limits are estimated.

Repository content is untrusted data. The engine does not execute code, use `eval`/`exec`, retrieve secrets or environment values, or make network calls. File path claims are resolved and constrained to the repository root. Route and CLI recognizers use AST shape and literal values; they do not import FastAPI, Flask, Click, or Typer. Router mounting and prefixes are not fully resolved, so uncertain route claims abstain.

## Guarded documentation patches

`docdrift_core.patches` constructs immutable in-memory span patches. Callers can target
explicit zero-based character offsets, use a `Claim`'s one-based line and line-local
span, or request an exact-text target only when it occurs once. Every path verifies the
expected original text and rejects stale or ambiguous targets. The default guard limits
the larger of removed/inserted span lengths to 1,000 characters and the larger physical
line count to 5; callers can provide smaller or larger positive limits. Patch results
retain both full document versions and the affected span. No patch function writes files.

`docdrift_core.fix_verification.reverify_candidate_patch` uses `markdown-it-py` to parse
the candidate document, applies the edit only to an in-memory string, and re-extracts all
supported claims on the physical lines touched by the replacement. It requires the
intended claim to be located uniquely and verifies every extracted claim in that region
with the existing deterministic-first checker and, when configured and eligible, the
existing grounded verification orchestration. The structured result reports parser
status, extraction coverage, and each claim's finding separately. A candidate is
verified only when parsing and extraction succeed and every required claim is accepted
as `true`. CommonMark is permissive, so parser acceptance does not prove stylistic
validity or detect every malformed-looking construct; extraction covers only patterns
supported by DocDrift. It never writes the document or publishes a fix.

## Pull request reporting

The worker stores a review-comment line only when the claim's exact Markdown line appears as an added line in the no-renames unified diff between the run's pinned base and head. This covers additions and the new side of modifications; unchanged context, deletions, malformed diffs, and unsupported paths have no inline anchor and remain in the Check Run and summary. Publication rechecks the open pull request's base and head before sending plain `RIGHT`-side comments. It enforces the run's severity threshold and comment budget, excludes ignored findings, and uses a stable hidden marker so retries can update an existing comment.

`docdrift_worker.fix_integration` calls a configured `FixCandidateClient` only for deterministic false findings that have unignored, current-checkout evidence. The Anthropic adapter returns only a structured replacement string for the existing span; the core patch builder and full edited-region reverification then pass the complete result, patch, claim, revision, and changed-line map to the delivery planner. Without explicit LLM enablement and complete configuration, the default worker has no proposal provider configured. Provider errors, stale evidence, unsuccessful reverification, invalid locations, and out-of-diff targets produce no suggestion.

`docdrift_worker.fix_delivery.plan_verified_fix_delivery` is a pure planning boundary. It requires the complete successful edited-region verification result, a patch that exactly matches that result, a valid changed-line map, and matching analyzed/current PR head SHAs. A safe target line in the PR diff selects `inline_suggestion`; all other cases retain the existing finding as the annotation/summary fallback. The worker passes planner-approved suggestions to the publisher in memory during the same job invocation. The publisher substitutes a GitHub suggestion block into that finding's existing budgeted inline comment only when the plan, finding, location, and head still match and the live PR revision check succeeds. Existing severity thresholds, comment budgets, ignore rules, run idempotency, and stale-run protections still apply. Candidate patches and verification results are not persisted, so a retry after transient proposal data is lost safely publishes the original finding without a suggestion.

## Private repository checkout

Migration `0012_private_repository_checkout` records repository visibility from the signed
GitHub webhook and the authenticated App inventory. For a private repository, the worker
requires the persisted GitHub repository ID and its associated App installation ID, then
mints an installation token restricted to that repository with `contents: read` and
`pull_requests: read`. It requests an archive for the webhook-pinned head SHA directly over
HTTPS and validates the PR head/base before using its diff as an inline-location map.
The short-lived token is sent only in an in-process HTTP authorization header; it is not
passed to Git, written to the archive, persisted, or logged. Redirects are limited to
GitHub's HTTPS codeload host. Archive extraction rejects traversal, links, special files,
oversized payloads and excessive entries. The temporary checkout is deleted after analysis.
Until a complete private-repository Python impact map is available, private repositories
use a conservative full scan; an unavailable or stale PR diff disables inline suggestions.
Public repositories continue using the existing pinned Git checkout.

## Repository settings workflow

Repository behavior remains configured by `.docdrift.yml`. The dashboard Settings page
validates supported glob exclusions, claim-ID ignores, severity, and inline comment limits,
then offers copy/download and a generated file preview. It does not persist configuration
to DocDrift or mutate GitHub; the maintainer adds the file at the repository root and commits
it for a subsequent analysis. `source.exclude` patterns are passed to the shared core index
and matching paths are omitted from source evidence. Invalid configuration fails analysis
rather than being silently ignored.

## Explicit feedback persistence

Migration `0008_feedback_events` adds an append-only feedback ledger for explicit
`fix_accepted`, `fix_rejected`, and `false_positive` events. Each record carries the finding,
run, and repository IDs; composite foreign keys ensure those records describe one consistent
ownership chain. A unique `(source, source_event_id)` key makes a repeated logical submission
idempotent. A later choice is recorded as a new event rather than overwriting history.
`docdrift_api.feedback` contains persistence, retrieval, and metrics primitives used by the
authenticated API. Fix decisions retain the exact published suggestion identity. The metric
uses each suggestion's latest accepted/rejected decision, so repeated acceptance does not
inflate counts and a later rejection or acceptance changes the current outcome while preserving
the event history. Suggestions without a decision remain pending and are excluded from the
acceptance denominator. False-positive reports are counted once per finding and excluded from
that denominator. With no decided suggestions, the rate is `null` (unknown), not zero.

Migration `0009_dashboard_auth_suggestions` adds server-side GitHub OAuth sessions and
published-suggestion identities. Migration `0010_suggestion_outcome_identity` records the
exact suggestion on accepted/rejected feedback. It backfills old decisions only when exactly
one suggestion matches that event's finding and run; ambiguous historical events remain in the
audit log but are excluded from suggestion outcome metrics. OAuth state is time-limited and HMAC-protected; the session
cookie contains a random opaque token whose hash is stored in PostgreSQL. The GitHub OAuth
access token is encrypted at rest using `DOCDRIFT_SESSION_ENCRYPTION_KEY`. Mutating routes
require a double-submit CSRF token checked against the stored session hash. Every private
repository request checks the OAuth token's live repository inventory and matches the trusted
GitHub repository ID to a repository with an active DocDrift installation. Missing
OAuth settings fail closed. Configure the client ID, secret, encryption key, and exact callback
URI; production uses HTTPS and secure cookies. GitHub access checks require network access and
were not live-tested in the unit suite.

`POST /repositories/sync` populates installations and repositories before the first pull-request
webhook. It accepts no installation ID. OAuth credentials and GitHub App credentials have
separate roles: the current session's OAuth token lists repositories visible to that user through
`GET /user/repos`, while a server-generated App JWT lists current installations and mints
short-lived installation tokens to fetch each installation's complete repository inventory.
Only inventories that overlap the user's OAuth-visible repositories are synchronized. The API
requests metadata read only, fetches every repository page, and upserts records by GitHub
repository ID in one database transaction. Renames update `full_name`, and repositories absent
from a successfully refreshed inventory are detached from that installation. Identity conflicts
and GitHub/API failures fail the sync without claiming success. Repeated syncs are safe.
`GET /repositories` intersects the live App installation inventory, the signed-in user's live
OAuth-visible repositories, and persisted repository associations; stale records alone grant no
dashboard access. The route uses the existing session and does not return either token or App
credentials. This flow needs no migration; the GitHub installation and repository tables already
provide the required identifiers.

The worker writes a published-suggestion row only after GitHub returns a successful inline
comment response for a planner-approved suggestion. The record includes the finding/run/repo,
analyzed head, path/line, SHA-256 patch fingerprint, comment ID, and the exact physical
before/after documentation lines from the verified patch. Migration `0011_verified_suggestion_preview`
adds nullable text fields so older published suggestions remain readable. The authorized run-detail
API exposes preview text only for published suggestions; it does not expose unverified candidates.
The dashboard labels the preview as a verified proposal and explains that feedback records a
decision but does not apply the GitHub suggestion. Retries update the same identity. Candidate
proposals and failed/stale publication attempts do not create accepted feedback records. The dashboard
routes are `POST /suggestions/{id}/feedback` for accepted or
rejected outcomes, `POST /findings/{id}/feedback` for false-positive reports, `GET
/runs/{id}/feedback`, `GET /findings/{id}/feedback`, and
`GET /repositories/{id}/feedback/metrics`. The metrics response gives accepted, rejected,
false-positive, pending, numerator, denominator, and a rate of currently accepted suggestions
divided by currently decided suggestions. False positives and unknown outcomes are excluded,
and zero decided suggestions return `null`. Feedback is append-only and idempotent by
authenticated actor plus caller idempotency key. GitHub merge/close and review-comment events
are not treated as proof of per-suggestion acceptance. The dashboard loads persisted feedback
history after refresh and disables the action matching the current decision while leaving the
opposite accepted/rejected choice available as an explicit transition.

`<!-- docdrift-ignore -->` is a standalone, single-line exclusion marker. It applies only to claims extracted from the next physical Markdown line in the same file. It cannot cross blank lines or affect another document. The marker is recorded as the persisted ignore reason; ordinary HTML comments are unchanged. Repository-level claim-ID and document exclusions take precedence over marker reasons.
