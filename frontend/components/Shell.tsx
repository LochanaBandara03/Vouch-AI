"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState } from "react";
import Logo from "@/components/Logo";
import NotificationBell from "@/components/NotificationBell";
import { api, Me, Role } from "@/lib/api";
import { supabase } from "@/lib/supabase";

const NAV: { href: string; label: string; roles: Role[] }[] = [
  { href: "/audits", label: "Audits", roles: ["admin", "auditor"] },
  { href: "/bills", label: "Bills (OCR)", roles: ["admin", "auditor"] },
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

  const redirectToReview = me?.status === "active" && me.role === "reviewer" && path.startsWith("/audits");
  useEffect(() => {
    if (redirectToReview) router.replace("/review");
  }, [redirectToReview, router]);

  const signOut = () => supabase.auth.signOut().then(() => router.replace("/login"));

  if (error)
    return (
      <div className="mx-auto max-w-md space-y-4 p-8">
        <p className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{error}</p>
        <div className="flex items-center gap-4 text-sm">
          <button onClick={() => window.location.reload()} className="rounded-full bg-ink px-5 py-2 font-medium text-mist hover:bg-ink/85">
            Retry
          </button>
          <button onClick={signOut} className="text-muted underline underline-offset-2 hover:text-ink">
            Sign out
          </button>
        </div>
      </div>
    );
  if (!me) return <p className="p-8 text-muted">Loading…</p>;

  if (me.status === "pending")
    return (
      <div className="mx-auto mt-24 w-[calc(100%-2rem)] max-w-md space-y-4 rounded-[2rem] border border-ink/15 bg-paper p-8">
        <Logo size={28} className="text-2xl" />
        <h1 className="font-serif text-3xl">Waiting for admin approval</h1>
        <p className="text-sm text-muted">
          Your account ({me.email}) has been created
          {me.requested_role ? ` and you asked to be a ${me.requested_role}` : ""}. An admin must approve it before you
          can use Vouch AI. Check back later.
        </p>
        <div className="flex items-center gap-4 text-sm">
          <button onClick={() => window.location.reload()} className="rounded-full bg-ink px-5 py-2 font-medium text-mist hover:bg-ink/85">
            Check again
          </button>
          <button onClick={signOut} className="text-muted underline underline-offset-2 hover:text-ink">
            Sign out
          </button>
        </div>
      </div>
    );

  if (redirectToReview) return <p className="p-8 text-muted">Loading…</p>;

  const allowed = NAV.find((n) => path.startsWith(n.href))?.roles;
  const blocked = allowed && !allowed.includes(me.role);

  return (
    <MeContext.Provider value={me}>
      <header className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b bg-mist px-4 py-3 sm:px-8">
        <Logo size={28} className="text-2xl" />
        <nav className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
          {NAV.filter((n) => n.roles.includes(me.role)).map((n) => (
            <Link key={n.href} href={n.href} className="text-muted hover:text-ink">
              {n.label}
            </Link>
          ))}
        </nav>
        <span className="ml-auto text-sm text-muted">
          {me.email} · {me.role}
        </span>
        <NotificationBell userId={me.id} />
        <button className="text-sm text-muted hover:text-ink" onClick={signOut}>
          Sign out
        </button>
      </header>
      <main className="mx-auto max-w-5xl p-4 sm:p-8">
        {blocked ? <p className="text-red-900">Your role cannot open this page.</p> : children}
      </main>
    </MeContext.Provider>
  );
}
