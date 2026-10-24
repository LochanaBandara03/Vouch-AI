"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, homeFor, RequestedRole } from "@/lib/api";
import { supabase } from "@/lib/supabase";

const ROLE_CHOICES: { value: RequestedRole; label: string; blurb: string }[] = [
  { value: "auditor", label: "Auditor", blurb: "Runs audits and uploads data." },
  { value: "reviewer", label: "Reviewer", blurb: "Confirms or rejects high-risk findings." },
];

const CONFIRM_EMAIL = "Check your email to confirm your account, then sign in.";

export default function Login() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [mode, setMode] = useState<"in" | "up">("in");
  const [requestedRole, setRequestedRole] = useState<RequestedRole>("auditor");
  const [message, setMessage] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function goHome() {
    try {
      const me = await api.me();
      router.replace(homeFor(me.role));
    } catch {
      router.replace("/audits");
    }
  }

  useEffect(() => {
    supabase.auth.getSession().then(({ data }) => {
      if (data.session) goHome();
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [router]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (submitting) return;
    setMessage(null);
    setNotice(null);
    setSubmitting(true);
    try {
      if (mode === "in") {
        const { error } = await supabase.auth.signInWithPassword({ email, password });
        if (error) return setMessage(error.message);
        return await goHome();
      }
      const { data, error } = await supabase.auth.signUp({
        email,
        password,
        options: { data: { requested_role: requestedRole } },
      });
      if (error) return setMessage(error.message);
      // No session means the project still asks for email confirmation first.
      if (!data.session) return setNotice(CONFIRM_EMAIL);
      await goHome();
    } catch (err) {
      setMessage((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form onSubmit={submit} className="mx-auto mt-24 w-[calc(100%-2rem)] max-w-sm space-y-3 rounded-[2rem] border border-ink/15 bg-paper p-8">
      <h1 className="font-serif text-4xl">{mode === "in" ? "Sign in" : "Create account"}</h1>
      <input className="w-full rounded-full border border-ink/25 bg-mist px-4 py-2.5" type="email" placeholder="Email"
        aria-label="Email" autoComplete="email" required
        value={email} onChange={(e) => setEmail(e.target.value)} />
      <input className="w-full rounded-full border border-ink/25 bg-mist px-4 py-2.5" type="password" placeholder="Password"
        aria-label="Password" autoComplete={mode === "in" ? "current-password" : "new-password"} required
        minLength={6} value={password} onChange={(e) => setPassword(e.target.value)} />
      {mode === "up" && (
        <fieldset className="space-y-2">
          <legend className="mb-1 text-sm text-muted">I am joining as</legend>
          {ROLE_CHOICES.map((r) => (
            <label key={r.value}
              className={`flex cursor-pointer items-start gap-3 rounded-[2rem] border px-4 py-3 text-sm ${
                requestedRole === r.value ? "border-ink bg-mist" : "border-ink/25 bg-mist hover:border-ink/50"
              }`}>
              <input type="radio" name="requested_role" value={r.value} className="mt-1"
                aria-label={r.label} checked={requestedRole === r.value}
                onChange={() => setRequestedRole(r.value)} required />
              <span>
                <span className="block font-medium">{r.label}</span>
                <span className="block text-muted">{r.blurb}</span>
              </span>
            </label>
          ))}
        </fieldset>
      )}
      {message && <p role="alert" className="text-sm text-red-900">{message}</p>}
      {notice && <p role="status" className="rounded-xl border border-sage bg-sage-soft p-3 text-sm">{notice}</p>}
      <button disabled={submitting} className="w-full rounded-full bg-ink py-3 text-mist hover:bg-ink/85 disabled:opacity-50">
        {submitting ? "Please wait…" : mode === "in" ? "Sign in" : "Sign up"}
      </button>
      <button type="button" className="w-full text-sm text-muted hover:text-ink"
        onClick={() => { setMode(mode === "in" ? "up" : "in"); setMessage(null); setNotice(null); }}>
        {mode === "in" ? "Need an account? Sign up" : "Have an account? Sign in"}
      </button>
    </form>
  );
}
