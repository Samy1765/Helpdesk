import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { Eye, EyeOff, ShieldCheck } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { useApi } from "../hooks/useApi";
import { ApiError } from "../services/api";
import type { AuthConfig } from "../services/types";
import { Field, FormError, Notice, Spinner } from "../components/ui";
import AuthShell from "./AuthShell";

export default function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const { data: authConfig } = useApi<AuthConfig>("/meta/auth-config");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [mfaCode, setMfaCode] = useState("");
  const [needsMfa, setNeedsMfa] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(username, password, needsMfa ? mfaCode : undefined);
      navigate((location.state as { from?: string } | null)?.from || "/dashboard", { replace: true });
    } catch (err) {
      if (err instanceof ApiError && err.status === 403 && err.message === "MFA_REQUIRED") {
        setNeedsMfa(true);
        setError(null);
      } else {
        setError(err instanceof ApiError && err.status >= 500
          ? "The service desk is not responding right now. Please try again in a minute."
          : err instanceof Error ? err.message : "Sign-in failed");
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthShell title="Sign in" subtitle="Use your company username or corporate email address.">
      {authConfig?.sso_enabled && (
        <div className="mb-4 border-b border-line pb-4">
          <a href="/api/v1/auth/sso/login" className="btn-secondary w-full">
            <ShieldCheck className="size-4" aria-hidden /> Sign in with {authConfig.sso_provider_name}
          </a>
        </div>
      )}

      <form onSubmit={submit} className="space-y-4" noValidate>
        <Field label="Username or work email" htmlFor="username">
          <input id="username" className="input" autoComplete="username" placeholder="Username or work email"
            value={username} onChange={(e) => setUsername(e.target.value)} required autoFocus />
        </Field>
        <Field label="Password" htmlFor="password">
          <div className="relative">
            <input id="password" className="input pr-10" type={showPassword ? "text" : "password"}
              autoComplete="current-password" placeholder="Enter your password"
              value={password} onChange={(e) => setPassword(e.target.value)} required />
            <button type="button" onClick={() => setShowPassword((s) => !s)}
              className="absolute right-2 top-1/2 -translate-y-1/2 rounded-sm p-1 text-meta hover:text-ink"
              aria-label={showPassword ? "Hide password" : "Show password"}>
              {showPassword ? <EyeOff className="size-4" aria-hidden /> : <Eye className="size-4" aria-hidden />}
            </button>
          </div>
        </Field>
        {needsMfa && (
          <div className="space-y-2">
            <Notice tone="info">Enter the 6-digit verification code from your authenticator app.</Notice>
            <Field label="Authenticator code" htmlFor="mfa-code">
              <input id="mfa-code" className="input mono" inputMode="numeric" autoComplete="one-time-code"
                placeholder="123456" maxLength={6} value={mfaCode} onChange={(e) => setMfaCode(e.target.value)} required autoFocus />
            </Field>
          </div>
        )}
        <FormError message={error} />
        <button className="btn-primary w-full" disabled={busy || !username || !password || (needsMfa && mfaCode.trim().length < 6)}>
          {busy && <Spinner />} {needsMfa ? "Verify and sign in" : "Sign in"}
        </button>
      </form>

      <div className="mt-4 border-t border-line pt-4 text-xs text-meta">
        {authConfig?.allow_self_registration ? (
          <p className="text-sm">
            New employee?{" "}
            <Link to="/register" className="font-medium text-brand hover:underline">Create an account</Link>
          </p>
        ) : (
          <p>
            Access is restricted to provisioned corporate employees
            {authConfig?.allowed_domains?.length ? ` (${authConfig.allowed_domains.map((d) => `@${d}`).join(", ")})` : ""}.
            Contact IT Administration to request an account.
          </p>
        )}
      </div>
    </AuthShell>
  );
}
