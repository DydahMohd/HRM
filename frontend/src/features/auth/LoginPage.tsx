import { Building2, CircleAlert } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "./AuthContext";

export function LoginPage() {
  const { isReady, session, initializationError, login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [organizationSlug, setOrganizationSlug] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();

  if (isReady && session) return <Navigate to="/" replace />;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await login(email, password, organizationSlug.trim() || undefined);
      const destination = (location.state as { from?: string } | null)?.from ?? "/";
      navigate(destination, { replace: true });
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : "Sign-in failed.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="auth-screen">
      <section className="auth-card" aria-labelledby="login-title">
        <div className="auth-brand">
          <span className="auth-brand-mark"><Building2 size={21} /></span>
          <span>smart<span>hr</span></span>
        </div>
        <div className="auth-heading">
          <span className="eyebrow">SECURE WORKSPACE</span>
          <h1 id="login-title">Welcome back</h1>
          <p>Sign in to your organization's SmartHR workspace.</p>
        </div>

        {(error || initializationError) && (
          <div className="auth-error" role="alert">
            <CircleAlert size={17} />
            <span>{error ?? initializationError}</span>
          </div>
        )}

        <form className="auth-form" onSubmit={handleSubmit}>
          <label>
            Work email
            <input
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </label>
          <label>
            Password
            <input
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </label>
          <label>
            Workspace slug <span className="optional-label">optional for single-workspace accounts</span>
            <input
              type="text"
              autoComplete="organization"
              value={organizationSlug}
              onChange={(event) => setOrganizationSlug(event.target.value)}
            />
          </label>
          <button type="submit" className="auth-submit" disabled={submitting}>
            {submitting ? "Signing in…" : "Sign in"}
          </button>
        </form>

        <div className="auth-links">
          <Link to="/forgot-password">Forgot password?</Link>
        </div>
        <p className="auth-security-note">Your session uses a short-lived access token and a secure, HttpOnly refresh cookie.</p>
      </section>
    </main>
  );
}
