import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Eye, EyeOff } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { useApi } from "../hooks/useApi";
import type { AuthConfig } from "../services/types";
import { Field, FormError, Notice, Spinner } from "../components/ui";
import AuthShell from "./AuthShell";

export default function RegisterPage() {
  const { register } = useAuth();
  const navigate = useNavigate();
  const { data: authConfig } = useApi<AuthConfig>("/meta/auth-config");
  const { data: departments } = useApi<{ id: number; name: string; is_support_team: boolean }[]>("/meta/departments");
  const [form, setForm] = useState({ full_name: "", email: "", username: "", password: "", department_id: "", job_title: "" });
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await register({ ...form, department_id: form.department_id ? Number(form.department_id) : null, job_title: form.job_title || undefined });
      navigate("/dashboard", { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Registration failed");
    } finally {
      setBusy(false);
    }
  };

  if (authConfig && !authConfig.allow_self_registration) {
    return (
      <AuthShell title="Corporate accounts only" subtitle="Public self-registration is turned off.">
        <div className="space-y-4">
          <Notice tone="info">
            Employee accounts are created and verified by IT Administration. Please ask your IT team to provision your corporate account.
          </Notice>
          <Link to="/login" className="btn-primary w-full">Back to sign in</Link>
        </div>
      </AuthShell>
    );
  }

  return (
    <AuthShell title="Create an account" subtitle="For verified corporate employees only.">
      <form onSubmit={submit} className="space-y-4">
        <Field label="Full name" htmlFor="full_name"><input id="full_name" className="input" value={form.full_name} onChange={set("full_name")} required minLength={2} autoComplete="name" /></Field>
        <Field label="Corporate email" htmlFor="email"
          hint={authConfig?.allowed_domains?.length ? `Allowed domain: ${authConfig.allowed_domains.map((d) => `@${d}`).join(", ")}` : undefined}>
          <input id="email" className="input" type="email" value={form.email} onChange={set("email")} required autoComplete="email" />
        </Field>
        <Field label="Username" htmlFor="username" hint="Letters, numbers, dots and underscores.">
          <input id="username" className="input" value={form.username} onChange={set("username")} required minLength={3} pattern="[A-Za-z0-9_.]+" autoComplete="username" />
        </Field>
        <Field label="Department" htmlFor="department">
          <select id="department" className="select" value={form.department_id} onChange={set("department_id")}>
            <option value="">Choose your department</option>
            {departments?.filter((d) => !d.is_support_team).map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
          </select>
        </Field>
        <Field label="Job title (optional)" htmlFor="job_title"><input id="job_title" className="input" value={form.job_title} onChange={set("job_title")} autoComplete="organization-title" /></Field>
        <Field label="Password" htmlFor="password" hint="At least 8 characters, with an upper-case letter, a lower-case letter and a number.">
          <div className="relative">
            <input id="password" className="input pr-10" type={showPassword ? "text" : "password"} autoComplete="new-password" value={form.password} onChange={set("password")} required minLength={8} />
            <button type="button" onClick={() => setShowPassword((s) => !s)}
              className="absolute right-2 top-1/2 -translate-y-1/2 rounded-sm p-1 text-meta hover:text-ink"
              aria-label={showPassword ? "Hide password" : "Show password"}>
              {showPassword ? <EyeOff className="size-4" aria-hidden /> : <Eye className="size-4" aria-hidden />}
            </button>
          </div>
        </Field>
        <FormError message={error} />
        <button className="btn-primary w-full" disabled={busy}>{busy && <Spinner />} Create account</button>
      </form>
      <p className="mt-4 border-t border-line pt-4 text-sm text-meta">Already registered? <Link to="/login" className="font-medium text-brand hover:underline">Sign in</Link></p>
    </AuthShell>
  );
}
