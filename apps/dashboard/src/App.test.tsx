import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { MemoryRouter, useLocation } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import App from "./App";
import { API, detail, repository } from "./test/handlers";
import { server } from "./test/server";

function mount(path = "/") {
  document.cookie = "docdrift_csrf=test-token; path=/";
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(<QueryClientProvider client={queryClient}><MemoryRouter initialEntries={[path]}><App /><LocationProbe /></MemoryRouter></QueryClientProvider>);
  return { ...view, queryClient };
}

function LocationProbe() {
  const location = useLocation();
  return <span data-testid="current-path">{location.pathname}</span>;
}

describe("dashboard", () => {
  it("shows a real unauthenticated state for a 401 session", async () => {
    server.use(http.get(`${API}/auth/session`, () => HttpResponse.json({ detail: "Authentication required." }, { status: 401 })));
    mount();
    expect(await screen.findByRole("button", { name: /continue with github/i })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "How it works" })).not.toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "DocDrift home" })).toHaveLength(2);
    expect(screen.getByRole("heading", { name: "Documentation that keeps up with your code." })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Detect drift" })).toBeInTheDocument();
    expect(screen.queryByText("octo/example")).not.toBeInTheDocument();
  });

  it("redirects unauthenticated protected routes to the welcome page", async () => {
    server.use(http.get(`${API}/auth/session`, () => HttpResponse.json({ detail: "Authentication required." }, { status: 401 })));
    mount("/settings");
    expect(await screen.findByRole("heading", { name: "Welcome to DocDrift" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("current-path")).toHaveTextContent("/"));
    expect(screen.queryByRole("heading", { name: "Settings" })).not.toBeInTheDocument();
  });

  it("shows a recoverable message after GitHub sign-in cancellation", async () => {
    server.use(http.get(`${API}/auth/session`, () => HttpResponse.json({ detail: "Authentication required." }, { status: 401 })));
    mount("/?auth_error=cancelled");
    expect(await screen.findByRole("alert")).toHaveTextContent(/sign-in was cancelled/i);
    expect(screen.getByRole("button", { name: /continue with github/i })).toBeEnabled();
  });

  it("shows progress while the session check is pending", async () => {
    server.use(http.get(`${API}/auth/session`, async () => {
      await delay(120);
      return HttpResponse.json({ github_login: "octocat", github_user_id: 123, expires_at: "2026-10-20T00:00:00Z", github_app_install_url: "https://github.com/apps/docdrift-test-app/installations/new" });
    }));
    mount();
    expect(screen.getByRole("status")).toHaveTextContent(/checking github session/i);
    expect(await screen.findByRole("heading", { name: "Overview" })).toBeInTheDocument();
  });

  it("renders authenticated overview and navigates to repository runs", async () => {
    const user = userEvent.setup(); mount();
    const repositoryLink = await screen.findByRole("link", { name: /octo\/example.*open pull request runs/i });
    await user.click(repositoryLink);
    expect(await screen.findByRole("heading", { name: "octo/example" })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: /pull request 48/i })).toBeInTheDocument();
  });

  it("shows finding claim, source evidence, and records suggestion feedback", async () => {
    document.cookie = "docdrift_csrf=test-token; path=/";
    const user = userEvent.setup(); mount("/runs/31");
    expect(await screen.findAllByText("The create_user function accepts name and email.")).toHaveLength(2);
    expect(screen.getByText((_content, element) => element?.textContent === "src/api.py:4")).toBeInTheDocument();
    expect(screen.getByText("def create_user(name):")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Verified correction preview" })).toHaveTextContent("Before");
    expect(screen.getByText("The create_user function accepts name.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Accept" }));
    expect(await screen.findByText("Feedback recorded: fix accepted.")).toBeInTheDocument();
  });

  it("shows persisted feedback again after the run screen is refreshed", async () => {
    document.cookie = "docdrift_csrf=test-token; path=/";
    const events: Array<{ id: number; finding_id: number; run_id: number; repository_id: number; suggestion_id: number | null; category: string; reason: string | null; actor_github_user_id: number; created_at: string }> = [];
    server.use(
      http.get(`${API}/runs/:run_id/feedback`, () => HttpResponse.json({ items: events, limit: 100, offset: 0 })),
      http.post(`${API}/suggestions/:suggestion_id/feedback`, async ({ request }) => {
        const body = await request.json() as { category: string };
        const event = { id: 19, finding_id: 92, run_id: 31, repository_id: 12, suggestion_id: 7, category: body.category, reason: null, actor_github_user_id: 123, created_at: "2026-10-19T10:05:00Z" };
        events.push(event);
        return HttpResponse.json(event);
      }),
    );
    const user = userEvent.setup();
    const firstView = mount("/runs/31");
    await user.click(await screen.findByRole("button", { name: "Accept" }));
    expect(await screen.findByText("Feedback recorded: fix accepted.")).toBeInTheDocument();
    firstView.unmount();

    mount("/runs/31");
    const history = await screen.findByRole("region", { name: "Recorded maintainer feedback" });
    expect(within(history).getByText(/fix accepted/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Accepted" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Reject" })).toBeEnabled();
  });

  it("reuses the same idempotency key when the maintainer retries a failed feedback request", async () => {
    document.cookie = "docdrift_csrf=test-token; path=/";
    const keys: string[] = [];
    let attempts = 0;
    server.use(http.post(`${API}/suggestions/:suggestion_id/feedback`, async ({ request }) => {
      const body = await request.json() as { idempotency_key: string };
      keys.push(body.idempotency_key);
      attempts += 1;
      if (attempts === 1) return HttpResponse.json({ detail: "Temporary failure" }, { status: 503 });
      return HttpResponse.json({ id: 4, finding_id: 92, run_id: 31, repository_id: 12, suggestion_id: 7, category: "fix_accepted", reason: null, actor_github_user_id: 123, created_at: "2026-10-19T10:05:00Z" });
    }));
    const user = userEvent.setup(); mount("/runs/31");
    await user.click(await screen.findByRole("button", { name: "Accept" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/retry this action to safely reuse its idempotency key/i);
    await user.click(screen.getByRole("button", { name: "Accept" }));
    expect(await screen.findByText("Feedback recorded: fix accepted.")).toBeInTheDocument();
    expect(keys).toHaveLength(2);
    expect(keys[1]).toBe(keys[0]);
  });

  it("submits rejection and false-positive feedback through their eligible controls", async () => {
    document.cookie = "docdrift_csrf=test-token; path=/";
    const events: Array<{ id: number; finding_id: number; run_id: number; repository_id: number; suggestion_id: number | null; category: string; reason: string | null; actor_github_user_id: number; created_at: string }> = [];
    server.use(
      http.get(`${API}/runs/:run_id/feedback`, () => HttpResponse.json({ items: events, limit: 100, offset: 0 })),
      http.post(`${API}/suggestions/:suggestion_id/feedback`, async ({ request, params }) => {
        const body = await request.json() as { category: string };
        const event = { id: 21, finding_id: 92, run_id: 31, repository_id: 12, suggestion_id: Number(params.suggestion_id), category: body.category, reason: null, actor_github_user_id: 123, created_at: "2026-10-19T10:05:00Z" };
        events.push(event);
        return HttpResponse.json(event);
      }),
      http.post(`${API}/findings/:finding_id/feedback`, async ({ request }) => {
        const body = await request.json() as { category: string };
        const event = { id: 22, finding_id: 92, run_id: 31, repository_id: 12, suggestion_id: null, category: body.category, reason: null, actor_github_user_id: 123, created_at: "2026-10-19T10:06:00Z" };
        events.push(event);
        return HttpResponse.json(event);
      }),
    );
    const user = userEvent.setup(); mount("/runs/31");
    await user.click(await screen.findByRole("button", { name: "Reject" }));
    expect(await screen.findByText("Feedback recorded: fix rejected.")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Rejected" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Accept" })).toBeEnabled();
    await user.click(screen.getByRole("button", { name: /report false positive/i }));
    expect(await screen.findByText("Feedback recorded: false positive.")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "False positive reported" })).toBeDisabled();
  });

  it("renders an empty repository state", async () => {
    server.use(http.get(`${API}/repositories`, () => HttpResponse.json([])));
    mount("/repositories");
    expect(await screen.findByRole("heading", { name: "Connect a repository to get started" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Choose repositories to monitor" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /install or manage the docdrift github app/i })).toHaveAttribute("href", "https://github.com/apps/docdrift-test-app/installations/new");
  });

  it("shows the supported next action when no repository is monitored", async () => {
    server.use(http.get(`${API}/repositories`, () => HttpResponse.json([])));
    mount("/");
    expect(await screen.findByRole("heading", { name: "Connect your first repository to start monitoring documentation drift." })).toBeInTheDocument();
    expect(screen.getByText(/does not start an immediate full scan/i)).toBeInTheDocument();
  });

  it("automatically synchronizes repositories after authentication and opens the App installation flow", async () => {
    const calls: Request[] = [];
    server.use(http.post(`${API}/repositories/sync`, ({ request }) => {
      calls.push(request);
      expect(request.headers.get("X-CSRF-Token")).toBe("test-token");
      return HttpResponse.json({ synced_installations: 2, synced_repositories: 3 });
    }));
    mount("/repositories?setup_action=install&installation_id=untrusted");
    expect(await screen.findByText("octo/example")).toBeInTheDocument();
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0].url).toBe(`${API}/repositories/sync`);
    expect(calls[0].url).not.toContain("untrusted");
    expect(screen.getByRole("button", { name: /connect \/ manage repositories/i })).toBeEnabled();
    expect(screen.getByRole("link", { name: /manage github app access/i })).toHaveAttribute("href", "https://github.com/apps/docdrift-test-app/installations/new");
  });

  it("shows a direct GitHub App connect action on the post-login overview", async () => {
    server.use(http.get(`${API}/repositories`, () => HttpResponse.json([])));
    mount("/");
    expect(await screen.findByRole("link", { name: "Choose repositories" })).toHaveAttribute("href", "/repositories");
  });

  it("shows recoverable feedback when automatic synchronization fails", async () => {
    server.use(http.post(`${API}/repositories/sync`, () => HttpResponse.json({ detail: "Repository synchronization failed." }, { status: 503 })));
    mount("/repositories");
    expect(await screen.findByRole("alert")).toHaveTextContent(/automatic repository synchronization could not be completed/i);
    expect(screen.getByRole("button", { name: "Retry automatic sync" })).toBeEnabled();
  });

  it("filters the repository list by owner or repository name", async () => {
    server.use(http.get(`${API}/repositories`, () => HttpResponse.json([
      { id: 12, full_name: "octo/example" }, { id: 13, full_name: "acme/docs-service" },
    ])));
    const user = userEvent.setup();
    mount("/repositories");
    expect(await screen.findByText("octo/example")).toBeInTheDocument();
    await user.type(screen.getByRole("searchbox", { name: "Search repositories" }), "acme");
    expect(screen.getByText("acme/docs-service")).toBeInTheDocument();
    expect(screen.queryByText("octo/example")).not.toBeInTheDocument();
    expect(screen.getByText("1 of 2")).toBeInTheDocument();
  });

  it("preserves hidden selections while filtering and saves the explicit monitoring set", async () => {
    document.cookie = "docdrift_csrf=test-token; path=/";
    const payloads: unknown[] = [];
    server.use(
      http.get(`${API}/repositories`, () => HttpResponse.json([{ id: 12, full_name: "octo/example" }])),
      http.get(`${API}/repositories/available`, () => HttpResponse.json([
        { id: 12, full_name: "octo/example", is_private: false, connected: true },
        { id: 13, full_name: "acme/docs-service", is_private: true, connected: false },
      ])),
      http.put(`${API}/repositories/connections`, async ({ request }) => {
        expect(request.headers.get("X-CSRF-Token")).toBe("test-token");
        payloads.push(await request.json());
        return HttpResponse.json({ connected_repositories: 2 });
      }),
    );
    const user = userEvent.setup();
    mount("/repositories");
    await user.click(await screen.findByRole("button", { name: /connect \/ manage repositories/i }));
    expect(await screen.findByRole("dialog", { name: "Choose repositories" })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /octo\/example/i })).toBeChecked();
    await user.type(screen.getByRole("searchbox", { name: "Search available repositories" }), "acme");
    await user.click(screen.getByRole("checkbox", { name: /acme\/docs-service/i }));
    expect(screen.queryByRole("checkbox", { name: /octo\/example/i })).not.toBeInTheDocument();
    await user.clear(screen.getByRole("searchbox", { name: "Search available repositories" }));
    expect(screen.getByRole("checkbox", { name: /octo\/example/i })).toBeChecked();
    await user.click(screen.getByRole("button", { name: "Save monitored repositories" }));
    await waitFor(() => expect(payloads).toEqual([{ repository_ids: [12, 13] }]));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("offers a retry when GitHub repository availability cannot be checked", async () => {
    let attempts = 0;
    server.use(http.get(`${API}/repositories/available`, () => {
      attempts += 1;
      return attempts === 1
        ? HttpResponse.json({ detail: "unavailable" }, { status: 503 })
        : HttpResponse.json([{ id: 12, full_name: "octo/example", is_private: false, connected: false }]);
    }));
    const user = userEvent.setup();
    mount("/repositories");
    await user.click(await screen.findByRole("button", { name: /connect \/ manage repositories/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load data");
    await user.click(screen.getByRole("button", { name: "Retry availability check" }));
    expect(await screen.findByRole("checkbox", { name: /octo\/example/i })).not.toBeChecked();
  });

  it("disconnects only the chosen repository through the CSRF-protected endpoint", async () => {
    document.cookie = "docdrift_csrf=test-token; path=/";
    let disconnected = false;
    const deletes: Request[] = [];
    server.use(
      http.get(`${API}/repositories`, () => HttpResponse.json(disconnected ? [] : [repository])),
      http.delete(`${API}/repositories/:repository_id/connection`, ({ request }) => {
        deletes.push(request);
        expect(request.headers.get("X-CSRF-Token")).toBe("test-token");
        disconnected = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const user = userEvent.setup();
    mount("/repositories");
    expect(await screen.findByText("octo/example")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Disconnect" }));
    expect(await screen.findByRole("heading", { name: "Connect a repository to get started" })).toBeInTheDocument();
    expect(deletes).toHaveLength(1);
    expect(deletes[0].url).toContain("/repositories/12/connection");
  });

  it("generates repository settings without claiming server-side persistence", async () => {
    const user = userEvent.setup();
    mount("/settings");
    expect(await screen.findByText(/does not change github or save settings to the server/i)).toBeInTheDocument();
    await user.type(screen.getByLabelText(/documentation exclusions/i), "docs/generated/**");
    await user.type(screen.getByLabelText(/source exclusions/i), "src/generated/**");
    expect((screen.getByLabelText("Generated .docdrift.yml") as HTMLTextAreaElement).value).toContain('docs/generated/**');
    expect((screen.getByLabelText("Generated .docdrift.yml") as HTMLTextAreaElement).value).toContain('src/generated/**');
  });

  it("reports when clipboard access is unavailable and keeps download available", async () => {
    const writeText = vi.spyOn(navigator.clipboard, "writeText").mockRejectedValueOnce(new Error("clipboard denied"));
    const user = userEvent.setup();
    mount("/settings");
    await user.click(await screen.findByRole("button", { name: "Copy configuration" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Clipboard access was unavailable");
    expect(screen.getByRole("button", { name: "Download .docdrift.yml" })).toBeEnabled();
    writeText.mockRestore();
  });

  it("synchronizes repositories with CSRF and reports success only after the API accepts it", async () => {
    document.cookie = "docdrift_csrf=test-token; path=/";
    const connectionWrites: Request[] = [];
    server.use(
      http.post(`${API}/repositories/sync`, ({ request }) => {
        expect(request.headers.get("X-CSRF-Token")).toBe("test-token");
        return HttpResponse.json({ synced_installations: 1, synced_repositories: 1 });
      }),
      http.put(`${API}/repositories/connections`, ({ request }) => {
        connectionWrites.push(request);
        return HttpResponse.json({ connected_repositories: 1 });
      }),
    );
    const user = userEvent.setup();
    mount("/repositories");
    await user.click(await screen.findByRole("button", { name: "Sync repositories" }));
    expect(await screen.findByRole("status")).toHaveTextContent(/synchronization complete: 1 repositories available/i);
    expect(await screen.findByText("octo/example")).toBeInTheDocument();
    expect(connectionWrites).toHaveLength(0);
  });

  it("does not report an installation as connected when synchronization fails", async () => {
    document.cookie = "docdrift_csrf=test-token; path=/";
    server.use(http.post(`${API}/repositories/sync`, () => HttpResponse.json({ detail: "Repository synchronization failed. Please retry." }, { status: 503 })));
    const user = userEvent.setup();
    mount("/repositories");
    await user.click(await screen.findByRole("button", { name: "Sync repositories" }));
    expect(await screen.findByText("Repository synchronization failed. Please retry in a moment.")).toBeInTheDocument();
    expect(screen.queryByText(/synchronization complete/i)).not.toBeInTheDocument();
  });

  it("clears authenticated caches and returns to the welcome page after sign out", async () => {
    document.cookie = "docdrift_csrf=test-token; path=/";
    const user = userEvent.setup();
    const view = mount("/");
    expect(await screen.findByRole("heading", { name: "Overview" })).toBeInTheDocument();
    expect(view.queryClient.getQueryCache().getAll().length).toBeGreaterThan(1);
    await user.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Welcome to DocDrift" })).toBeInTheDocument();
    expect(screen.queryByText("octocat")).not.toBeInTheDocument();
    await waitFor(() => {
      expect(view.queryClient.getQueryData(["session"])).toBeUndefined();
      expect(view.queryClient.getQueryCache().getAll()
        .filter((query) => query.queryKey[0] !== "session" && query.state.data !== undefined)).toHaveLength(0);
    });
    expect(screen.getByTestId("current-path")).toHaveTextContent("/");
  });

  it("keeps the current identity and reports recovery guidance when sign out cannot reach the API", async () => {
    document.cookie = "docdrift_csrf=test-token; path=/";
    server.use(http.post(`${API}/auth/logout`, async () => {
      await delay(80);
      return HttpResponse.json({ detail: "Service unavailable" }, { status: 503 });
    }));
    const user = userEvent.setup();
    mount("/settings");
    expect(await screen.findByRole("heading", { name: "Settings" })).toBeInTheDocument();
    const button = screen.getByRole("button", { name: "Sign out" });
    await user.click(button);
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not confirm sign-out/i);
    expect(screen.getByText("octocat")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Welcome to DocDrift" })).not.toBeInTheDocument();
  });

  it("keeps long repository and source paths readable in their existing views", async () => {
    const longRepository = `${"o".repeat(39)}/${"r".repeat(90)}`;
    const longPath = `docs/${"nested-directory/".repeat(9)}reference-guide.md`;
    server.use(
      http.get(`${API}/repositories`, () => HttpResponse.json([{ id: 12, full_name: longRepository }])),
      http.get(`${API}/runs/:run_id`, () => HttpResponse.json({
        ...detail,
        findings: [{ ...detail.findings[0], document_path: longPath, document_line: 874,
          evidence: [{ ...detail.findings[0].evidence[0], path: `src/${"deep-module/".repeat(8)}handlers.py` }] }],
      })),
    );
    const detailView = mount("/runs/31");
    expect(await screen.findByText((_content, element) => element?.textContent === `${longPath}:874`)).toBeInTheDocument();
    expect(screen.getByText((_content, element) => element?.textContent === `src/${"deep-module/".repeat(8)}handlers.py:4`)).toBeInTheDocument();
    detailView.unmount();
    mount("/repositories");
    expect(await screen.findByText(longRepository)).toBeInTheDocument();
  });

  it("reports forbidden API responses without showing private data", async () => {
    server.use(http.get(`${API}/repositories`, () => HttpResponse.json({ detail: "Forbidden" }, { status: 403 })));
    mount();
    expect(await screen.findByRole("alert")).toHaveTextContent(/access denied/i);
  });

  it("handles null acceptance rate as no outcomes", async () => {
    server.use(http.get(`${API}/repositories/:repository_id/feedback/metrics`, () => HttpResponse.json({ accepted_fixes: 0, rejected_fixes: 0, false_positives: 1, pending_suggestions: 1, numerator: 0, denominator: 0, acceptance_rate: null })));
    mount("/runs/31");
    expect(await screen.findByText("Acceptance rate")).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByText("—").length).toBeGreaterThan(0));
  });

  it("marks the current section and supports keyboard navigation", async () => {
    const user = userEvent.setup();
    mount();
    const repositoryLink = await screen.findByRole("link", { name: /octo\/example.*open pull request runs/i });
    repositoryLink.focus();
    expect(repositoryLink).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(await screen.findByRole("heading", { name: "octo/example" })).toBeInTheDocument();
    expect(within(screen.getByRole("navigation", { name: "Main navigation" }))
      .getByRole("link", { name: "Repositories" })).toHaveAttribute("aria-current", "page");
  });
});
