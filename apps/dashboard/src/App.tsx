import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { ApiError, getSession, logout } from "./api/client";
import { AppShell, WelcomePage } from "./components/AppShell";
import { ErrorPanel, LoadingState } from "./components/ui";
import { Overview } from "./screens/Overview";
import { Repositories, RepositoryPage } from "./screens/Repositories";
import { RunPage } from "./screens/RunPage";
import { SettingsPage } from "./screens/SettingsPage";

export default function App() {
  const [signedOut, setSignedOut] = useState(false);
  const session = useQuery({ queryKey: ["session"], queryFn: getSession, retry: false, enabled: !signedOut });
  const queryClient = useQueryClient();
  const location = useLocation();
  const navigate = useNavigate();
  useEffect(() => {
    const handleUnauthorized = () => {
      void queryClient.cancelQueries();
      queryClient.clear();
      setSignedOut(true);
      const publicLocation = location.pathname === "/" ? `${location.pathname}${location.search}` : "/";
      navigate(publicLocation, { replace: true });
    };
    window.addEventListener("docdrift:unauthorized", handleUnauthorized);
    return () => window.removeEventListener("docdrift:unauthorized", handleUnauthorized);
  }, [location.pathname, location.search, navigate, queryClient]);
  const signOut = useMutation({
    mutationFn: logout,
    onSuccess: () => {
      void queryClient.cancelQueries();
      queryClient.clear();
      setSignedOut(true);
      navigate("/", { replace: true });
    },
  });

  if (signedOut) return <WelcomePage />;
  if (session.isPending) return <main className="full-page-state"><LoadingState label="Checking GitHub session…" /></main>;
  if (session.isError && session.error instanceof ApiError && session.error.status === 401) {
    if (location.pathname !== "/") return <Navigate to="/" replace />;
    return <WelcomePage />;
  }
  if (session.isError) return <main className="full-page-state"><ErrorPanel error={session.error} /></main>;

  return (
    <AppShell
      login={session.data.github_login}
      onSignOut={() => signOut.mutate()}
      signOutPending={signOut.isPending}
      signOutError={signOut.isError
        ? signOut.error instanceof ApiError && signOut.error.status === 403
          ? "Sign out needs a fresh security token. Reload this page and try again."
          : "DocDrift could not confirm sign-out. This workspace remains open; retry or reload when the service is available."
        : undefined}
    >
      <Routes>
        <Route path="/" element={<Overview />} />
        <Route path="/repositories" element={<Repositories />} />
        <Route path="/repositories/:repositoryId" element={<RepositoryPage />} />
        <Route path="/runs/:runId" element={<RunPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="*" element={<p className="route-not-found">The requested dashboard page does not exist.</p>} />
      </Routes>
    </AppShell>
  );
}
