import { expect, test } from "@playwright/test";

test("dashboard shell loads", async ({ page }) => {
  await page.route("**/auth/session", async (route) => route.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ detail: "Authentication required." }) }));
  await page.goto("/");
  await expect(page.getByRole("button", { name: /continue with github/i })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Documentation that keeps up with your code." })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Verify evidence" })).toBeVisible();
});

test("authenticated navigation remains available on a narrow viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/auth/session", (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ github_login: "octocat", github_user_id: 123, expires_at: "2026-10-20T00:00:00Z", github_app_install_url: "https://github.com/apps/docdrift-test-app/installations/new" }) }));
  await page.route("**/repositories/sync", (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ synced_installations: 0, synced_repositories: 0 }) }));
  await page.route("**/repositories", (route) => route.fulfill({ status: 200, contentType: "application/json", body: "[]" }));
  await page.goto("/");
  await page.getByRole("button", { name: "Open navigation" }).click();
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toBeVisible();
  await page.getByRole("link", { name: "Repositories" }).click();
  await expect(page.getByRole("heading", { name: "Repositories", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Connect a repository to get started" })).toBeVisible();
});

test("sign out clears the workspace and protected navigation returns to welcome", async ({ page }) => {
  let signedIn = true;
  await page.addInitScript(() => { document.cookie = "docdrift_csrf=e2e-csrf; path=/"; });
  await page.route("**/auth/session", (route) => route.fulfill({
    status: signedIn ? 200 : 401,
    contentType: "application/json",
    body: JSON.stringify(signedIn
      ? { github_login: "octocat", github_user_id: 123, expires_at: "2026-10-20T00:00:00Z", github_app_install_url: "https://github.com/apps/docdrift-test-app/installations/new" }
      : { detail: "Authentication required." }),
  }));
  await page.route("**/repositories/sync", (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ synced_installations: 0, synced_repositories: 0 }) }));
  await page.route("**/repositories", (route) => route.fulfill({ status: 200, contentType: "application/json", body: "[]" }));
  await page.route("**/auth/logout", async (route) => {
    signedIn = false;
    await route.fulfill({ status: 204, body: "" });
  });
  await page.goto("/");
  await expect(page.getByText("octocat", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Welcome to DocDrift" })).toBeVisible();
  await expect(page.getByText("octocat", { exact: true })).toHaveCount(0);
  await page.goto("/settings");
  await expect(page).toHaveURL(/127\.0\.0\.1:5173\/$/);
  await expect(page.getByRole("button", { name: /continue with github/i })).toBeVisible();
});

test("welcome and repository layouts avoid horizontal page overflow at target widths", async ({ page }) => {
  await page.route("**/auth/session", (route) => route.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ detail: "Authentication required." }) }));
  for (const width of [1440, 1024, 768, 390]) {
    await page.setViewportSize({ width, height: width < 500 ? 844 : 900 });
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Documentation that keeps up with your code." })).toBeVisible();
    const dimensions = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, viewport: document.documentElement.clientWidth }));
    expect(dimensions.scroll).toBeLessThanOrEqual(dimensions.viewport);
  }
});

test("shows verified correction previews and generates repository settings", async ({ page }) => {
  await page.route("**/auth/session", (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ github_login: "octocat", github_user_id: 123, expires_at: "2026-10-20T00:00:00Z", github_app_install_url: "https://github.com/apps/docdrift-test-app/installations/new" }) }));
  await page.route("**/repositories/sync", (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ synced_installations: 1, synced_repositories: 1 }) }));
  await page.route("http://localhost:8000/runs/31", (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
    id: 31, repository_id: 12, pull_request_number: 48, head_sha: "a".repeat(40), base_sha: "b".repeat(40),
    status: "completed", publication_status: "published", created_at: "2026-10-19T10:00:00Z", findings_count: 1, false_count: 1, unverifiable_count: 0,
    findings: [{ id: 92, claim_id: "claim-92", claim_type: "default_value", subject: "timeout", claim_text: "The default timeout is 30 seconds.",
      document_path: "docs/README.md", document_line: 4, verdict: "false", explanation: "The source uses 60 seconds.", verification_method: "deterministic", deterministic: true,
      ignored: false, ignore_reason: null, evidence: [{ path: "src/client.py", line: 1, snippet: "def connect(timeout=60):" }],
      suggestions: [{ id: 7, publication_status: "published", document_path: "docs/README.md", document_line: 4, head_sha: "a".repeat(40), published_at: "2026-10-19T10:01:00Z",
        original_text: "The default timeout is 30 seconds.", replacement_text: "The default timeout is 60 seconds." }],
    }],
  }) }));
  await page.route("**/runs/31/feedback", (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: [], limit: 100, offset: 0 }) }));
  await page.route("**/repositories/12/feedback/metrics", (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ accepted_fixes: 0, rejected_fixes: 0, false_positives: 0, pending_suggestions: 1, numerator: 0, denominator: 0, acceptance_rate: null }) }));
  await page.goto("/runs/31");
  const preview = page.getByRole("region", { name: "Verified correction preview" });
  await expect(preview).toContainText("The default timeout is 30 seconds.");
  await expect(preview).toContainText("The default timeout is 60 seconds.");
  await page.goto("/settings");
  await page.getByLabel(/documentation exclusions/i).fill("docs/generated/**");
  await expect(page.getByLabel("Generated .docdrift.yml")).toHaveValue(/docs\/generated\/\*\*/);
  await expect(page.getByText(/does not change github or save settings to the server/i)).toBeVisible();
});
