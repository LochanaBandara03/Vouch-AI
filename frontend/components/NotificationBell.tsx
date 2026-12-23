"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, Notification } from "@/lib/api";
import { supabase } from "@/lib/supabase";

// Realtime can miss an insert, so the list is also refreshed on a slow poll.
const POLL_MS = 30000;

function ago(iso: string): string {
  const mins = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 60000));
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const hours = Math.floor(mins / 60);
  return hours < 24 ? `${hours} h ago` : `${Math.floor(hours / 24)} d ago`;
}

export default function NotificationBell({ userId }: { userId: string }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<Notification[]>([]);
  const [unread, setUnread] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);

  const load = useCallback(() => {
    api.notifications()
      .then((r) => { setItems(r.items); setUnread(r.unread); setError(null); })
      .catch((e) => setError((e as Error).message));
  }, []);

  useEffect(() => {
    load();
    const channel = supabase
      .channel(`notifications-${userId}`)
      .on("postgres_changes", { event: "INSERT", schema: "public", table: "notifications", filter: `user_id=eq.${userId}` }, load)
      .subscribe();
    const timer = setInterval(() => { if (!document.hidden) load(); }, POLL_MS);
    return () => { supabase.removeChannel(channel); clearInterval(timer); };
  }, [userId, load]);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", esc); };
  }, [open]);

  const openItem = async (n: Notification) => {
    setOpen(false);
    if (!n.read_at) await api.markNotificationRead(n.id).catch(() => {});
    load();
    if (n.link) router.push(n.link);
  };
  const readAll = () => api.markAllNotificationsRead().then(load).catch((e) => setError((e as Error).message));

  return (
    <div ref={box} className="relative">
      <button
        onClick={() => setOpen((v) => !v)}
        aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"}
        aria-expanded={open}
        className="relative rounded-full px-2 py-1 text-muted hover:text-ink"
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0" />
        </svg>
        {unread > 0 && (
          <span className="absolute -right-1 -top-1 min-w-4 rounded-full bg-ink px-1 text-center text-[10px] font-medium leading-4 text-mist">
            {unread > 99 ? "99+" : unread}
          </span>
        )}
      </button>
      {open && (
        <div role="region" aria-label="Notifications" aria-live="polite" className="absolute right-0 z-20 mt-2 w-80 max-w-[calc(100vw-2rem)] rounded-2xl border border-ink/15 bg-paper shadow-lg">
          <div className="flex items-center justify-between border-b px-4 py-2 text-sm">
            <span className="font-medium">Notifications</span>
            {unread > 0 && <button onClick={readAll} className="text-muted underline underline-offset-2 hover:text-ink">Mark all read</button>}
          </div>
          {error && <p role="alert" className="px-4 py-2 text-xs text-red-900">{error}</p>}
          <ul className="max-h-96 divide-y overflow-y-auto">
            {items.length === 0 && <li className="px-4 py-6 text-center text-sm text-muted">Nothing yet.</li>}
            {items.map((n) => (
              <li key={n.id}>
                <button onClick={() => openItem(n)} className="block w-full px-4 py-3 text-left text-sm hover:bg-mist">
                  <span className="flex items-center gap-2">
                    {!n.read_at && (
                      <>
                        <span className="h-2 w-2 shrink-0 rounded-full bg-ink" aria-hidden="true" />
                        <span className="sr-only">Unread: </span>
                      </>
                    )}
                    <span className="font-medium">{n.title}</span>
                  </span>
                  {n.body && <span className="mt-0.5 block text-muted">{n.body}</span>}
                  <span className="mt-1 block text-xs text-muted">{ago(n.created_at)}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
