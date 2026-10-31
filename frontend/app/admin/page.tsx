"use client";

import { useCallback, useEffect, useState } from "react";
import Shell, { useMe } from "@/components/Shell";
import SuppressionsPanel from "@/components/SuppressionsPanel";
import TriageModelPanel from "@/components/TriageModelPanel";
import { api, Role, User } from "@/lib/api";

const ROLES: Role[] = ["admin", "auditor", "reviewer"];

function Users() {
  const me = useMe();
  const [users, setUsers] = useState<User[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => setUsers(await api.users()), []);
  useEffect(() => { load().catch((e) => setError(e.message)); }, [load]);

  async function change(id: string, role: Role) {
    setError(null);
    try {
      await api.setRole(id, role);
      await load();
    } catch (e) { setError((e as Error).message); }
  }

  return (
    <div className="space-y-6">
      {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{error}</p>}
      {users === null && !error && <p className="text-sm text-muted">Loading…</p>}
      {users && (
        <section className="space-y-3">
          <h2 className="text-lg font-semibold">Users</h2>
          <div className="divide-y overflow-hidden rounded-[2rem] border border-ink/15 bg-paper">
            {users?.map((u) => (
              <div key={u.id} className="flex flex-wrap items-center gap-4 p-4 text-sm">
                <span className="flex-1">{u.email}</span>
                {u.requested_role && <span className="text-muted">requested {u.requested_role}</span>}
                <select value={u.role} aria-label={`Role for ${u.email ?? u.id}`} disabled={u.id === me.id} onChange={(e) => change(u.id, e.target.value as Role)}
                  className="rounded-full border border-ink/25 bg-mist px-3 py-1">
                  {ROLES.map((r) => <option key={r}>{r}</option>)}
                </select>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

export default function Page() {
  return <Shell><div className="space-y-10"><Users /><SuppressionsPanel /><TriageModelPanel /></div></Shell>;
}
