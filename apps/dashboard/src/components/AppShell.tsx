import { useEffect, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation, useSearchParams } from "react-router-dom";
import { Button } from "./ui";
import { signIn } from "../api/client";

function Brand() {
  return (
    <Link className="brand" to="/" aria-label="DocDrift home">
      <span className="brand-mark" aria-hidden="true">D</span>
      <span className="brand-copy">DocDrift<small>Documentation intelligence</small></span>
    </Link>
  );
}

function NavigationIcon({ name }: { name: "overview" | "repositories" | "settings" }) {
  const paths = {
    overview: <><path d="M3 11.5 10 5l7 6.5V17H3z" /><path d="M7 17v-4h6v4" /></>,
    repositories: <><rect x="3" y="4" width="14" height="12" rx="1.5" /><path d="M7 8h6M7 11h6M7 14h3" /></>,
    settings: <><circle cx="10" cy="10" r="3" /><path d="m10 2 1.2 1.7 2.1.2.4 2 1.7 1.1-.8 2 0 2-1.8 1-.5 2-2.1.1L10 16l-1.2-1.7-2.1-.2-.4-2-1.7-1.1.8-2 0-2 1.8-1 .5-2 2.1-.1z" /></>,
  };
  return <svg className="nav-icon" aria-hidden="true" viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">{paths[name]}</svg>;
}

export function AppShell({
  login,
  onSignOut,
  signOutPending,
  signOutError,
  children,
}: {
  login: string;
  onSignOut: () => void;
  signOutPending: boolean;
  signOutError?: string;
  children: ReactNode;
}) {
  const [navigationOpen, setNavigationOpen] = useState(false);
  const location = useLocation();
  useEffect(() => setNavigationOpen(false), [location.pathname]);
  useEffect(() => {
    if (!navigationOpen) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setNavigationOpen(false);
    };
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [navigationOpen]);

  return (
    <div className="app-shell">
      <header className="mobile-bar">
        <Brand />
        <Button
          className="mobile-menu-toggle"
          aria-label={navigationOpen ? "Close navigation" : "Open navigation"}
          aria-controls="workspace-navigation"
          aria-expanded={navigationOpen}
          onClick={() => setNavigationOpen((open) => !open)}
        >
          {navigationOpen ? <span aria-hidden="true" className="close-glyph">×</span> : (
            <svg aria-hidden="true" viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8">
              <path d="M3 5h14M3 10h14M3 15h14" />
            </svg>
          )}
        </Button>
      </header>
      {navigationOpen && <button className="drawer-backdrop" aria-label="Close navigation" onClick={() => setNavigationOpen(false)} />}
      <aside id="workspace-navigation" className={`sidebar${navigationOpen ? " sidebar-open" : ""}`}>
        <Brand />
        <div className="sidebar-navigation">
          <p className="nav-caption">Workspace</p>
          <nav aria-label="Main navigation">
            <NavLink end to="/"><NavigationIcon name="overview" />Overview</NavLink>
            <NavLink to="/repositories"><NavigationIcon name="repositories" />Repositories</NavLink>
            <NavLink to="/settings"><NavigationIcon name="settings" />Settings</NavLink>
          </nav>
        </div>
        <div className="account-panel">
          <span className="account-avatar" aria-hidden="true">{login.slice(0, 1).toUpperCase()}</span>
          <span className="account-copy" title={login}>{login}<small>GitHub account</small></span>
          <Button variant="quiet" className="sign-out" disabled={signOutPending} onClick={onSignOut}>
            {signOutPending ? "Signing out…" : "Sign out"}
          </Button>
          {signOutError && <p className="account-error" role="alert">{signOutError}</p>}
        </div>
      </aside>
      <main className="main-content">{children}</main>
    </div>
  );
}

const features = [
  { title: "Detect drift", description: "Identify documentation claims that no longer match the code." },
  { title: "Verify evidence", description: "Review each finding against source evidence and its documented location." },
  { title: "Review corrections", description: "Discuss verified suggestions in the pull request workflow." },
];

export function WelcomePage() {
  const [searchParams] = useSearchParams();
  const authError = searchParams.get("auth_error");
  const authMessage = authError === "cancelled"
    ? "GitHub sign-in was cancelled. You can try again whenever you are ready."
    : authError === "failed"
      ? "GitHub sign-in could not be completed. Check your GitHub account and try again."
      : undefined;
  return (
    <main className="welcome-page">
      <header className="welcome-header">
        <Brand />
        <a className="welcome-nav-link" href="#features">How it works</a>
      </header>
      <section className="welcome-content" aria-labelledby="welcome-title">
        <div className="welcome-intro">
          <p className="eyebrow">Documentation intelligence for engineering teams</p>
          <h1 id="welcome-title">Documentation that keeps up with your code.</h1>
          <p className="welcome-description">Detect documentation drift, verify claims against source code and review evidence-backed corrections directly on GitHub.</p>
          <div className="welcome-features" id="features">
            {features.map((feature, index) => (
              <article className="welcome-feature" key={feature.title}>
                <span aria-hidden="true" className="feature-number">0{index + 1}</span>
                <div><h2>{feature.title}</h2><p>{feature.description}</p></div>
              </article>
            ))}
          </div>
        </div>
        <section className="welcome-auth-card" id="sign-in" aria-labelledby="sign-in-title">
          <span className="brand-mark welcome-mark" aria-hidden="true">D</span>
          <p className="eyebrow">Your documentation workspace</p>
          <h2 id="sign-in-title">Welcome to DocDrift</h2>
          <p>Sign in or get started with your GitHub account.</p>
          {authMessage && <p className="auth-error" role="alert">{authMessage}</p>}
          <Button variant="primary" className="sign-in-button" onClick={signIn}>
            <svg aria-hidden="true" viewBox="0 0 16 16" width="17" height="17" fill="currentColor">
              <path d="M8 0C3.58 0 0 3.58 0 8a8 8 0 0 0 5.47 7.59c.4.07.55-.17.55-.38v-1.33c-2.22.48-2.69-.94-2.69-.94-.36-.92-.89-1.17-.89-1.17-.73-.5.06-.49.06-.49.8.06 1.22.82 1.22.82.71 1.21 1.86.86 2.31.66.07-.52.28-.86.5-1.06-1.77-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82A7.65 7.65 0 0 1 8 4.04c.68 0 1.36.09 2 .27 1.53-1.03 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.28.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48v2.02c0 .21.15.46.55.38A8 8 0 0 0 16 8c0-4.42-3.58-8-8-8Z" />
            </svg>
            Continue with GitHub
          </Button>
          <p className="auth-note">Secure GitHub authentication. No separate password required.</p>
        </section>
      </section>
      <footer className="welcome-footer"><Brand /><span>© {new Date().getFullYear()} DocDrift</span></footer>
    </main>
  );
}
