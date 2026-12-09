import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { ApiError, getRepositories, getRuns, syncRepositories } from "../api/client";
import { Breadcrumbs, Button, EmptyState, ErrorPanel, FeedbackMessage, LoadingState, PageHeader, StatusBadge } from "../components/ui";
import { formatDate } from "../utils/date";

export function Repositories({
  installationUrl,
  bootstrapSyncStatus = "idle",
  bootstrapSyncResult,
  retryBootstrapSync,
}: {
  installationUrl?: string | null;
  bootstrapSyncStatus?: "idle" | "pending" | "error" | "success";
  bootstrapSyncResult?: { synced_installations: number; synced_repositories: number };
  retryBootstrapSync?: () => void;
}) {
  const [search, setSearch] = useState("");
  const queryClient = useQueryClient();
  const repositories = useQuery({ queryKey: ["repositories"], queryFn: getRepositories });
  const sync = useMutation({
    mutationFn: syncRepositories,
    onSuccess: async () => queryClient.invalidateQueries({ queryKey: ["repositories"] }),
  });
  const resultMessage = sync.data
    ? sync.data.synced_installations === 0
      ? "No DocDrift installations are available to this GitHub account."
      : sync.data.synced_repositories === 0
        ? "The DocDrift installation was found, but no repositories are currently accessible. Check the repositories selected for the App, then sync again."
        : `Synchronization complete: ${sync.data.synced_repositories} repositories available to the DocDrift installation.`
    : undefined;
  const syncError = sync.error instanceof ApiError && sync.error.status >= 500
    ? "Repository synchronization failed. Please retry in a moment."
    : sync.error?.message;
  const filteredRepositories = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    return (repositories.data ?? []).filter((repository) => repository.full_name.toLocaleLowerCase().includes(query));
  }, [repositories.data, search]);
  return (
    <>
      <PageHeader eyebrow="Your workspace" title="Repositories" description="Repositories authorized for your GitHub account and the DocDrift installation." />
      <div className="repository-sync-action">
        {installationUrl ? (
          <a className="button button-secondary" href={installationUrl}>
            Connect / manage repositories
          </a>
        ) : (
          <span className="repository-config-note">GitHub App installation link is not configured.</span>
        )}
        <Button variant="primary" disabled={sync.isPending || bootstrapSyncStatus === "pending"} onClick={() => sync.mutate()}>
          {sync.isPending ? "Synchronizing…" : "Sync repositories"}
        </Button>
      </div>
      {bootstrapSyncStatus === "pending" && <p className="repository-bootstrap-status" role="status">Checking your GitHub App installations and synchronizing authorized repositories…</p>}
      {bootstrapSyncStatus === "error" && (
        <div className="repository-bootstrap-error" role="alert">
          <span>Automatic repository synchronization could not be completed. Your workspace is still available; retry when GitHub is reachable.</span>
          {retryBootstrapSync && <Button variant="quiet" onClick={retryBootstrapSync}>Retry automatic sync</Button>}
        </div>
      )}
      <FeedbackMessage success={resultMessage} error={sync.isError ? syncError : undefined} />
      {repositories.isSuccess && repositories.data.length > 0 && (
        <div className="repository-tools">
          <label className="repository-search-label" htmlFor="repository-search">Search repositories</label>
          <input id="repository-search" className="repository-search" type="search" value={search}
            onChange={(event) => setSearch(event.target.value)} placeholder="Search by owner or repository name" />
          <span className="repository-result-count" aria-live="polite">{filteredRepositories.length} of {repositories.data.length}</span>
        </div>
      )}
      {repositories.isPending ? <LoadingState label="Loading repositories…" />
        : repositories.isError ? <ErrorPanel error={repositories.error} />
          : repositories.data.length && filteredRepositories.length ? (
            <ul className="repository-grid">
              {filteredRepositories.map((repository) => (
                <li key={repository.id}><Link className="repository-tile" to={`/repositories/${repository.id}`}>
                  <span className="repo-marker" aria-hidden="true">R</span>
                  <span className="tile-name">{repository.full_name}</span>
                  <span className="tile-description">Review analysis runs</span>
                  <span className="inline-link">Open repository →</span>
                </Link></li>
              ))}
            </ul>
          ) : repositories.data.length ? (
            <EmptyState title="No matching repositories" description="Try a different owner or repository name." />
          ) : (
            <section className="onboarding-panel" aria-labelledby="repository-onboarding-title">
              <p className="eyebrow">First-time setup</p>
              <h2 id="repository-onboarding-title">Connect a repository to get started</h2>
              <p>GitHub sign-in confirms your account. The DocDrift GitHub App separately needs access to the repositories you want analyzed.</p>
              {!sync.data && bootstrapSyncStatus === "success" && bootstrapSyncResult && (
                <p className="onboarding-note" role="status">
                  {bootstrapSyncResult.synced_repositories > 0
                    ? "Synchronization completed. Refreshing the authorized repository list…"
                    : "No repositories are currently available to both your GitHub account and the DocDrift App. Install or update the App and select the repositories to connect."}
                </p>
              )}
              {installationUrl ? (
                <a className="button button-primary repository-connect-button" href={installationUrl}>
                  Connect repositories on GitHub
                </a>
              ) : (
                <FeedbackMessage error="The GitHub App installation URL is not configured. Set DOCDRIFT_GITHUB_APP_SLUG in the API environment." />
              )}
              <ol className="onboarding-steps">
                <li><strong>Install or configure the DocDrift GitHub App.</strong> GitHub lets you choose all repositories or selected repositories.</li>
                <li><strong>Confirm your GitHub account has access</strong> to those repositories.</li>
                <li><strong>Return to DocDrift.</strong> The authorized repository list synchronizes automatically; manual sync remains available above.</li>
                <li><strong>Open or update a pull request</strong> in a connected repository to start analysis.</li>
              </ol>
              <p className="onboarding-note">A repository appears here only after GitHub confirms access through both your account and the DocDrift App.</p>
            </section>
          )}
    </>
  );
}

export function RepositoryPage() {
  const { repositoryId } = useParams();
  const id = Number(repositoryId);
  const repositories = useQuery({ queryKey: ["repositories"], queryFn: getRepositories });
  const runs = useQuery({ queryKey: ["runs", id], queryFn: () => getRuns(id), enabled: Number.isInteger(id) && id > 0 });
  if (repositories.isPending || runs.isPending) return <LoadingState label="Loading repository activity…" />;
  if (repositories.isError) return <ErrorPanel error={repositories.error} />;
  if (runs.isError) return <ErrorPanel error={runs.error} />;
  const repository = repositories.data.find((item) => item.id === id);
  if (!repository) return <EmptyState title="Repository unavailable" description="It may have been removed or your GitHub access may have changed." />;

  return (
    <>
      <Breadcrumbs items={[{ label: "Repositories", to: "/repositories" }, { label: repository.full_name }]} />
      <PageHeader eyebrow="Repository" title={repository.full_name} description="Pull request analyses and their current status." />
      <section className="surface-panel table-panel" aria-labelledby="run-table-title">
        <div className="panel-header"><div><p className="eyebrow">Analysis history</p><h2 id="run-table-title">Pull request runs</h2></div></div>
        {runs.data.length ? (
          <div className="table-scroll">
            <table>
              <thead><tr><th scope="col">Pull request</th><th scope="col">Status</th><th scope="col">Findings</th><th scope="col">Created</th><th scope="col"><span className="sr-only">Open run</span></th></tr></thead>
              <tbody>{runs.data.map((run) => (
                <tr key={run.id}>
                  <td><Link className="table-link" to={`/runs/${run.id}`}>#{run.pull_request_number}</Link><small className="sha-value">{run.head_sha.slice(0, 8)}</small></td>
                  <td><StatusBadge value={run.status} /></td>
                  <td><span className="count-value">{run.findings_count}</span><small className="table-secondary">{run.false_count} false · {run.unverifiable_count} unverifiable</small></td>
                  <td>{formatDate(run.created_at)}</td>
                  <td><Link className="table-link" aria-label={`View pull request ${run.pull_request_number}`} to={`/runs/${run.id}`}>View</Link></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : <EmptyState title="No pull request runs" description="Analysis runs will appear here after a pull request is received." />}
      </section>
    </>
  );
}
