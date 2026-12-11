import { ArrowLeft, Building2, CircleAlert, CircleCheck } from "lucide-react";
import { useState, type FormEvent } from "react";
import type { ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useAuth } from "./AuthContext";

function AuthFrame({ children, title }: { children: ReactNode; title: string }) {
  return (
    <main className="auth-screen">
      <section className="auth-card" aria-labelledby="reset-title">
        <div className="auth-brand">
          <span className="auth-brand-mark"><Building2 size={21} /></span>
          <span>smart<span>hr</span></span>
        </div>
        <div className="auth-heading">
          <span className="eyebrow">ACCOUNT RECOVERY</span>
          <h1 id="reset-title">{title}</h1>
        </div>
        {children}
      </section>
    </main>
  );
}

export function ForgotPasswordPage() {
  const { requestPasswordReset } = useAuth();
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await requestPasswordReset(email);
      setSent(true);
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : "Could not request a reset.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthFrame title="Reset your password">
      {sent ? (
        <div className="auth-success" role="status">
          <CircleCheck size={19} />
          <span>If an active account matches that email, reset instructions have been sent.</span>
        </div>
      ) : (
        <>
          <p className="auth-description">Enter your work email. If it belongs to an active account, we'll send a secure reset link.</p>
          {error && <div className="auth-error" role="alert"><CircleAlert size={17} /><span>{error}</span></div>}
          <form className="auth-form" onSubmit={handleSubmit}>
            <label>
              Work email
              <input
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(event) => setEmail(event.target.value)}
              />
            </label>
            <button type="submit" className="auth-submit" disabled={submitting}>
              {submitting ? "Sending…" : "Send reset link"}
            </button>
          </form>
        </>
      )}
      <Link className="auth-back-link" to="/login"><ArrowLeft size={15} /> Back to sign in</Link>
    </AuthFrame>
  );
}

export function ResetPasswordPage() {
  const { confirmPasswordReset } = useAuth();
  const [search] = useSearchParams();
  const uid = search.get("uid") ?? "";
  const token = search.get("token") ?? "";
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [complete, setComplete] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    if (password !== confirmation) {
      setError("Passwords do not match.");
      return;
    }
    setSubmitting(true);
    try {
      await confirmPasswordReset(uid, token, password);
      setComplete(true);
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : "Could not reset the password.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthFrame title="Choose a new password">
      {complete ? (
        <div className="auth-success" role="status">
          <CircleCheck size={19} />
          <span>Password updated. You can now sign in with your new password.</span>
        </div>
      ) : !uid || !token ? (
        <div className="auth-error" role="alert"><CircleAlert size={17} /><span>This reset link is incomplete or invalid.</span></div>
      ) : (
        <>
          {error && <div className="auth-error" role="alert"><CircleAlert size={17} /><span>{error}</span></div>}
          <form className="auth-form" onSubmit={handleSubmit}>
            <label>
              New password
              <input
                type="password"
                autoComplete="new-password"
                minLength={12}
                required
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
            </label>
            <label>
              Confirm new password
              <input
                type="password"
                autoComplete="new-password"
                minLength={12}
                required
                value={confirmation}
                onChange={(event) => setConfirmation(event.target.value)}
              />
            </label>
            <button type="submit" className="auth-submit" disabled={submitting}>
              {submitting ? "Updating…" : "Update password"}
            </button>
          </form>
        </>
      )}
      <Link className="auth-back-link" to="/login"><ArrowLeft size={15} /> Back to sign in</Link>
    </AuthFrame>
  );
}
