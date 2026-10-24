"use client";

import { useCallback, useEffect, useState } from "react";
import Shell, { useMe } from "@/components/Shell";
import { api, Role, User } from "@/lib/api";

const ROLES: Role[] = ["admin", "auditor", "reviewer"];

function Users() {
  const me = useMe();
  const [users, setUsers] = useState<User[]>([]);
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
    <div className="space-y-4">
      <h1 className="text-lg font-semibold">Users</h1>
      {error && <p className="rounded bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      <div className="divide-y rounded-lg border bg-white">
        {users.map((u) => (
          <div key={u.id} className="flex items-center gap-4 p-4 text-sm">
            <span className="flex-1">{u.email}</span>
            <select value={u.role} disabled={u.id === me.id} onChange={(e) => change(u.id, e.target.value as Role)}
              className="rounded border px-2 py-1">
              {ROLES.map((r) => <option key={r}>{r}</option>)}
            </select>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function Page() {
  return <Shell><Users /></Shell>;
}
