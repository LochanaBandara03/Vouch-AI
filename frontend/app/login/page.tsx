"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { supabase } from "@/lib/supabase";

export default function Login() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [mode, setMode] = useState<"in" | "up">("in");
  const [message, setMessage] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setMessage(null);
    const { error } =
      mode === "in"
        ? await supabase.auth.signInWithPassword({ email, password })
        : await supabase.auth.signUp({ email, password });
    if (error) return setMessage(error.message);
    if (mode === "up") {
      const { data } = await supabase.auth.getSession();
      if (!data.session) return setMessage("Check your email to confirm the account, then sign in.");
    }
    router.replace("/audits");
  }

  return (
    <form onSubmit={submit} className="mx-auto mt-24 w-96 space-y-3 rounded-[2rem] border border-ink/15 bg-paper p-8">
      <h1 className="font-serif text-4xl">{mode === "in" ? "Sign in" : "Create account"}</h1>
      <input className="w-full rounded-full border border-ink/25 bg-mist px-4 py-2.5" type="email" placeholder="Email" required
        value={email} onChange={(e) => setEmail(e.target.value)} />
      <input className="w-full rounded-full border border-ink/25 bg-mist px-4 py-2.5" type="password" placeholder="Password" required
        minLength={6} value={password} onChange={(e) => setPassword(e.target.value)} />
      {message && <p className="text-sm text-red-700">{message}</p>}
      <button className="w-full rounded-full bg-ink py-3 text-mist">{mode === "in" ? "Sign in" : "Sign up"}</button>
      <button type="button" className="w-full text-sm text-slate-500"
        onClick={() => setMode(mode === "in" ? "up" : "in")}>
        {mode === "in" ? "Need an account? Sign up" : "Have an account? Sign in"}
      </button>
    </form>
  );
}
