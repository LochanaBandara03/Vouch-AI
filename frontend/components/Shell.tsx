"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState } from "react";
import { api, Me, Role } from "@/lib/api";
import { supabase } from "@/lib/supabase";

const NAV: { href: string; label: string; roles: Role[] }[] = [
  { href: "/audits", label: "Audits", roles: ["admin", "auditor", "reviewer"] },
  { href: "/review", label: "Review queue", roles: ["admin", "reviewer"] },
  { href: "/admin", label: "Admin", roles: ["admin"] },
];

const MeContext = createContext<Me | null>(null);
export const useMe = () => useContext(MeContext)!;

export default function Shell({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const path = usePathname();
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    supabase.auth.getSession().then(async ({ data }) => {
      if (!data.session) return router.replace("/login");
      try {
        setMe(await api.me());
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }, [router]);

  if (error) return <p className="p-8 text-red-700">{error}</p>;
  if (!me) return <p className="p-8 text-slate-500">Loading…</p>;

  const allowed = NAV.find((n) => path.startsWith(n.href))?.roles;
  const blocked = allowed && !allowed.includes(me.role);

  return (
    <MeContext.Provider value={me}>
      <header className="flex items-center gap-6 border-b bg-mist px-8 py-3">
        <Link href="/" className="font-serif text-2xl">Vouch AI</Link>
        <nav className="flex gap-4 text-sm">
          {NAV.filter((n) => n.roles.includes(me.role)).map((n) => (
            <Link key={n.href} href={n.href} className="text-slate-600 hover:text-slate-900">
              {n.label}
            </Link>
          ))}
        </nav>
        <span className="ml-auto text-sm text-slate-500">
          {me.email} · {me.role}
        </span>
        <button
          className="text-sm text-slate-600 hover:text-slate-900"
          onClick={() => supabase.auth.signOut().then(() => router.replace("/login"))}
        >
          Sign out
        </button>
      </header>
      <main className="mx-auto max-w-5xl p-8">
        {blocked ? <p className="text-red-700">Your role cannot open this page.</p> : children}
      </main>
    </MeContext.Provider>
  );
}
