import createClient from "openapi-fetch";
import { z } from "zod";
import type { paths } from "./schema";

const baseUrl = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";
const client = createClient<paths>({ baseUrl, credentials: "include" });

export class ApiError extends Error {
  constructor(public readonly status: number, message: string) {
    super(message);
    this.name = "ApiError";
  }
}

const SessionSchema = z.object({ github_login: z.string(), github_user_id: z.number(), expires_at: z.string(), github_app_install_url: z.string().url().nullable() });
const RepositorySchema = z.object({ id: z.number(), full_name: z.string() });
const AvailableRepositorySchema = RepositorySchema.extend({ is_private: z.boolean(), connected: z.boolean() });
const RepositorySyncSchema = z.object({ synced_installations: z.number(), synced_repositories: z.number() });
const RunSchema = z.object({
  id: z.number(), repository_id: z.number(), pull_request_number: z.number(), head_sha: z.string(),
  base_sha: z.string().nullable(), status: z.string(), publication_status: z.string(),
  created_at: z.string(), findings_count: z.number(), false_count: z.number(), unverifiable_count: z.number(),
});
const RunDetailSchema = RunSchema.extend({
  findings: z.array(z.object({
    id: z.number(), claim_id: z.string(), claim_type: z.string(), subject: z.string(), claim_text: z.string(),
    document_path: z.string(), document_line: z.number(), verdict: z.string(), explanation: z.string(),
    verification_method: z.string(), deterministic: z.boolean(), ignored: z.boolean(), ignore_reason: z.string().nullable(),
    evidence: z.array(z.object({ path: z.string(), line: z.number(), snippet: z.string() })),
    suggestions: z.array(z.object({ id: z.number(), publication_status: z.string(), document_path: z.string(),
      document_line: z.number(), head_sha: z.string(), published_at: z.string().nullable(),
      original_text: z.string().nullable(), replacement_text: z.string().nullable() })),
  })),
});
const MetricsSchema = z.object({ accepted_fixes: z.number(), rejected_fixes: z.number(), false_positives: z.number(), pending_suggestions: z.number(),
  numerator: z.number(), denominator: z.number(), acceptance_rate: z.number().nullable() });
const FeedbackSchema = z.object({ id: z.number(), finding_id: z.number(), run_id: z.number(), repository_id: z.number(),
  suggestion_id: z.number().nullable(), category: z.string(), reason: z.string().nullable(), actor_github_user_id: z.number().nullable(), created_at: z.string() });
const FeedbackPageSchema = z.object({ items: z.array(FeedbackSchema), limit: z.number(), offset: z.number() });

export type Repository = z.infer<typeof RepositorySchema>;
export type AvailableRepository = z.infer<typeof AvailableRepositorySchema>;
export type RunSummary = z.infer<typeof RunSchema>;
export type RunDetail = z.infer<typeof RunDetailSchema>;
export type Finding = RunDetail["findings"][number];
export type FeedbackEvent = z.infer<typeof FeedbackSchema>;
export type FeedbackCategory = "fix_accepted" | "fix_rejected" | "false_positive";

async function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): Promise<T> {
  if (!result.response.ok) {
    if (result.response.status === 401 && typeof window !== "undefined") {
      window.dispatchEvent(new Event("docdrift:unauthorized"));
    }
    const payload = typeof result.error === "object" && result.error !== null
      ? result.error as { detail?: unknown; error?: { message?: unknown } }
      : {};
    const message = result.response.status >= 500
      ? "DocDrift could not complete this request. Try again in a moment."
      : typeof payload.detail === "string" ? payload.detail
        : typeof payload.error?.message === "string" ? payload.error.message
          : `Request failed (${result.response.status}).`;
    throw new ApiError(result.response.status, message);
  }
  return result.data as T;
}

export async function getSession() {
  return SessionSchema.parse(await unwrap(await client.GET("/auth/session")));
}
export async function getRepositories() {
  return z.array(RepositorySchema).parse(await unwrap(await client.GET("/repositories")));
}
export async function getAvailableRepositories() {
  return z.array(AvailableRepositorySchema).parse(await unwrap(await client.GET("/repositories/available")));
}
export async function syncRepositories() {
  const csrf = document.cookie.split(";").map((item) => item.trim()).find((item) => item.startsWith("docdrift_csrf="))?.split("=").slice(1).join("=");
  if (!csrf) throw new ApiError(403, "Your session is missing its CSRF token. Reload and try again.");
  const result = await client.POST("/repositories/sync", { headers: { "X-CSRF-Token": decodeURIComponent(csrf) } });
  return RepositorySyncSchema.parse(await unwrap(result));
}
export async function saveRepositoryConnections(repositoryIds: number[]) {
  const csrf = document.cookie.split(";").map((item) => item.trim()).find((item) => item.startsWith("docdrift_csrf="))?.split("=").slice(1).join("=");
  if (!csrf) throw new ApiError(403, "Your session is missing its CSRF token. Reload and try again.");
  const result = await client.PUT("/repositories/connections", {
    headers: { "X-CSRF-Token": decodeURIComponent(csrf) },
    body: { repository_ids: repositoryIds },
  });
  return z.object({ connected_repositories: z.number() }).parse(await unwrap(result));
}
export async function disconnectRepository(repositoryId: number) {
  const csrf = document.cookie.split(";").map((item) => item.trim()).find((item) => item.startsWith("docdrift_csrf="))?.split("=").slice(1).join("=");
  if (!csrf) throw new ApiError(403, "Your session is missing its CSRF token. Reload and try again.");
  await unwrap(await client.DELETE("/repositories/{repository_id}/connection", {
    params: { path: { repository_id: repositoryId } },
    headers: { "X-CSRF-Token": decodeURIComponent(csrf) },
  }));
}
export async function getRuns(repositoryId: number) {
  return z.array(RunSchema).parse(await unwrap(await client.GET("/repositories/{repository_id}/runs", {
    params: { path: { repository_id: repositoryId }, query: { limit: 50, offset: 0 } },
  })));
}
export async function getRun(runId: number) {
  const result = await client.GET("/runs/{run_id}", { params: { path: { run_id: runId } } });
  return RunDetailSchema.parse(await unwrap(result));
}
export async function getMetrics(repositoryId: number) {
  return MetricsSchema.parse(await unwrap(await client.GET("/repositories/{repository_id}/feedback/metrics", {
    params: { path: { repository_id: repositoryId } },
  })));
}
export async function getRunFeedback(runId: number) {
  const result = await client.GET("/runs/{run_id}/feedback", {
    params: { path: { run_id: runId }, query: { limit: 100, offset: 0 } },
  });
  return FeedbackPageSchema.parse(await unwrap(result)).items;
}
export async function submitFeedback(target: "suggestions" | "findings", id: number, category: FeedbackCategory, idempotencyKey = crypto.randomUUID()) {
  const csrf = document.cookie.split(";").map((item) => item.trim()).find((item) => item.startsWith("docdrift_csrf="))?.split("=").slice(1).join("=");
  if (!csrf) throw new ApiError(403, "Your session is missing its CSRF token. Reload and try again.");
  const body = { category, idempotency_key: idempotencyKey };
  const result = target === "suggestions"
    ? await client.POST("/suggestions/{suggestion_id}/feedback", { params: { path: { suggestion_id: id } }, headers: { "X-CSRF-Token": decodeURIComponent(csrf) }, body })
    : await client.POST("/findings/{finding_id}/feedback", { params: { path: { finding_id: id } }, headers: { "X-CSRF-Token": decodeURIComponent(csrf) }, body });
  return FeedbackSchema.parse(await unwrap(result));
}
export async function logout() {
  const csrf = document.cookie.split(";").map((item) => item.trim()).find((item) => item.startsWith("docdrift_csrf="))?.split("=").slice(1).join("=");
  if (!csrf) throw new ApiError(403, "Your session is missing its CSRF token.");
  await unwrap(await client.POST("/auth/logout", { headers: { "X-CSRF-Token": decodeURIComponent(csrf) } }));
}
export function signIn() { window.location.assign(`${baseUrl}/auth/github/login`); }
