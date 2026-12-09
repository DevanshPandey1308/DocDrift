import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { ApiError, disconnectRepository, getAvailableRepositories, getRepositories, getRuns, saveRepositoryConnections, syncRepositories } from "../api/client";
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
  const [selectionSearch, setSelectionSearch] = useState("");
  const [visibility, setVisibility] = useState<"all" | "public" | "private">("all");
  const [selectionOpen, setSelectionOpen] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
  const selectionInitialized = useRef(false);
  const queryClient = useQueryClient();
  const repositories = useQuery({ queryKey: ["repositories"], queryFn: getRepositories });
  const available = useQuery({ queryKey: ["available-repositories"], queryFn: getAvailableRepositories, enabled: selectionOpen, retry: false });
  const sync = useMutation({
    mutationFn: syncRepositories,
    onSuccess: async () => Promise.all([
      queryClient.invalidateQueries({ queryKey: ["repositories"] }),
      queryClient.invalidateQueries({ queryKey: ["available-repositories"] }),
    ]),
  });
  const saveSelection = useMutation({
    mutationFn: saveRepositoryConnections,
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["repositories"] }),
        queryClient.invalidateQueries({ queryKey: ["available-repositories"] }),
        queryClient.invalidateQueries({ queryKey: ["overview"] }),
      ]);
      setSelectionOpen(false);
    },
  });
  const disconnect = useMutation({
    mutationFn: disconnectRepository,
    onSuccess: async () => Promise.all([
      queryClient.invalidateQueries({ queryKey: ["repositories"] }),
      queryClient.invalidateQueries({ queryKey: ["available-repositories"] }),
      queryClient.invalidateQueries({ queryKey: ["overview"] }),
    ]),
  });
  useEffect(() => {
    if (selectionOpen && available.data && !selectionInitialized.current) {
      setSelectedIds(new Set(available.data.filter((repository) => repository.connected).map((repository) => repository.id)));
      selectionInitialized.current = true;
    }
  }, [selectionOpen, available.data]);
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
  const availableFiltered = useMemo(() => {
    const query = selectionSearch.trim().toLocaleLowerCase();
    return (available.data ?? []).filter((repository) =>
      repository.full_name.toLocaleLowerCase().includes(query)
      && (visibility === "all" || (visibility === "private") === repository.is_private));
  }, [available.data, selectionSearch, visibility]);
  const updateVisibleSelection = (selected: boolean) => {
    setSelectedIds((current) => {
      const next = new Set(current);
      for (const repository of availableFiltered) {
        if (selected) next.add(repository.id);
        else next.delete(repository.id);
      }
      return next;
    });
  };
  return (
    <>
      <PageHeader eyebrow="Your workspace" title="Repositories" description="Repositories you chose to monitor, from the access granted to DocDrift." />
      <div className="repository-sync-action">
        <Button variant="primary" onClick={() => { setSearch(""); setSelectionSearch(""); selectionInitialized.current = false; setSelectionOpen(true); }}>
          Connect / manage repositories
        </Button>
        {installationUrl && <a className="button button-secondary" href={installationUrl}>Manage GitHub App access</a>}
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
      {repositories.isPending ? <LoadingState label="Loading connected repositories…" />
        : repositories.isError ? <ErrorPanel error={repositories.error} />
          : repositories.data.length && filteredRepositories.length ? (
            <ul className="repository-grid">
              {filteredRepositories.map((repository) => (
                <li key={repository.id} className="repository-tile-item">
                  <Link className="repository-tile" to={`/repositories/${repository.id}`}>
                    <span className="repo-marker" aria-hidden="true">R</span>
                    <span className="tile-name">{repository.full_name}</span>
                    <span className="tile-description">Monitoring supported pull request events</span>
                    <span className="inline-link">Open analysis history →</span>
                  </Link>
                  <Button variant="quiet" disabled={disconnect.isPending} onClick={() => disconnect.mutate(repository.id)}>Disconnect</Button>
                </li>
              ))}
            </ul>
          ) : repositories.data.length ? (
            <EmptyState title="No matching repositories" description="Try a different owner or repository name." />
          ) : (
            <section className="onboarding-panel" aria-labelledby="repository-onboarding-title">
              <p className="eyebrow">Monitoring selection</p>
              <h2 id="repository-onboarding-title">Connect a repository to get started</h2>
              <p>GitHub access makes repositories available to choose. Connecting one here enables DocDrift analysis for supported pull request events.</p>
              {!sync.data && bootstrapSyncStatus === "success" && bootstrapSyncResult && (
                <p className="onboarding-note" role="status">
                  {bootstrapSyncResult.synced_repositories > 0
                    ? "GitHub authorization is synchronized. Choose which available repositories DocDrift should monitor."
                    : "No repositories are currently available to both your GitHub account and the DocDrift App. Install or update the App and select the repositories to connect."}
                </p>
              )}
              <Button variant="primary" className="repository-connect-button" onClick={() => { setSelectionSearch(""); selectionInitialized.current = false; setSelectionOpen(true); }}>Choose repositories to monitor</Button>
              {installationUrl
                ? <p><a className="inline-link" href={installationUrl}>Install or manage the DocDrift GitHub App</a></p>
                : <FeedbackMessage error="The GitHub App installation URL is not configured. Set DOCDRIFT_GITHUB_APP_SLUG in the API environment." />}
              <ol className="onboarding-steps">
                <li><strong>Install or configure the DocDrift GitHub App.</strong> GitHub lets you choose all repositories or selected repositories.</li>
                <li><strong>Confirm your GitHub account has access</strong> to those repositories.</li>
                <li><strong>Choose repositories here.</strong> Synchronization never opts repositories into monitoring by itself.</li>
                <li><strong>Open or update a pull request</strong> in a connected repository to start analysis. Connecting does not run an immediate full scan.</li>
              </ol>
              <p className="onboarding-note">Only repositories available to both your GitHub account and the DocDrift App can be selected.</p>
            </section>
          )}
      {disconnect.isError && <FeedbackMessage error="Could not disconnect this repository. Retry the action." />}
      {selectionOpen && (
        <div className="repository-dialog-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setSelectionOpen(false); }}>
          <section className="repository-selection-dialog" role="dialog" aria-modal="true" aria-labelledby="repository-selection-title" onKeyDown={(event) => { if (event.key === "Escape") setSelectionOpen(false); }}>
            <div className="panel-header">
              <div><p className="eyebrow">Monitoring</p><h2 id="repository-selection-title">Choose repositories</h2></div>
              <Button variant="quiet" aria-label="Close repository selection" onClick={() => setSelectionOpen(false)}>Close</Button>
            </div>
            <p className="repository-dialog-description">Select repositories DocDrift should monitor. Supported pull request events trigger analysis; selecting a repository does not start a full scan.</p>
            {available.isPending ? <LoadingState label="Checking GitHub and App access…" />
              : available.isError ? <div><ErrorPanel error={available.error} /><Button onClick={() => void available.refetch()}>Retry availability check</Button></div>
                : available.data.length === 0 ? (
                  <EmptyState title="No repositories available" description="Install the DocDrift GitHub App and grant it access to at least one repository, then sync again." action={installationUrl ? <a className="button button-secondary" href={installationUrl}>Manage GitHub App access</a> : undefined} />
                ) : (
                  <>
                    <div className="repository-dialog-tools">
                      <label className="sr-only" htmlFor="selection-search">Search available repositories</label>
                      <input id="selection-search" className="repository-search" type="search" value={selectionSearch} onChange={(event) => setSelectionSearch(event.target.value)} placeholder="Search repositories" />
                      <label className="sr-only" htmlFor="repository-visibility">Filter by visibility</label>
                      <select id="repository-visibility" className="repository-search" value={visibility} onChange={(event) => setVisibility(event.target.value as "all" | "public" | "private")}>
                        <option value="all">All visibility</option><option value="public">Public</option><option value="private">Private</option>
                      </select>
                      <span className="repository-result-count">{selectedIds.size} selected of {available.data.length}</span>
                    </div>
                    <div className="repository-selection-actions">
                      <Button variant="quiet" onClick={() => updateVisibleSelection(true)}>Select visible</Button>
                      <Button variant="quiet" onClick={() => updateVisibleSelection(false)}>Deselect visible</Button>
                    </div>
                    {availableFiltered.length ? <ul className="repository-selection-list">{availableFiltered.map((repository) => (
                      <li key={repository.id}>
                        <label><input type="checkbox" checked={selectedIds.has(repository.id)} onChange={(event) => setSelectedIds((current) => { const next = new Set(current); if (event.target.checked) next.add(repository.id); else next.delete(repository.id); return next; })} />
                          <span><strong>{repository.full_name}</strong><small>{repository.is_private ? "Private" : "Public"}{repository.connected ? " · Currently monitored" : " · Available"}</small></span>
                        </label>
                      </li>
                    ))}</ul> : <EmptyState title="No matching repositories" description="Change the search or visibility filter. Your selections outside this filter are preserved." />}
                  </>
                )}
            {saveSelection.isError && <FeedbackMessage error={saveSelection.error instanceof ApiError && saveSelection.error.status >= 500 ? "Could not save repository selection. Check the connection and retry." : saveSelection.error.message} />}
            <div className="repository-dialog-footer">
              <Button variant="secondary" onClick={() => setSelectionOpen(false)}>Cancel</Button>
              <Button variant="primary" disabled={!available.data || available.data.length === 0 || available.isPending || saveSelection.isPending} onClick={() => saveSelection.mutate([...selectedIds])}>
                {saveSelection.isPending ? "Saving selection…" : "Save monitored repositories"}
              </Button>
            </div>
          </section>
        </div>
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
