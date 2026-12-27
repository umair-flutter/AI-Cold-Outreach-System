"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { ReactNode, useEffect, useState } from "react";
import { api, getToken, getWorkspaceId, setWorkspaceId } from "@/lib/api";
import { cx } from "./ui";

const NAV = [
  { href: "/", label: "Dashboard", icon: "▦" },
  { href: "/leads", label: "Leads", icon: "☰" },
  { href: "/campaigns", label: "Campaigns", icon: "✉" },
  { href: "/inbox", label: "Replies", icon: "⇆", badge: "replies" },
  { href: "/tasks", label: "Tasks", icon: "✓", badge: "tasks" },
  { href: "/meetings", label: "Meetings", icon: "◷" },
  { href: "/deliverability", label: "Deliverability", icon: "⛨" },
  { href: "/dnc", label: "Do-not-contact", icon: "⊘" },
  { href: "/settings", label: "Settings", icon: "⚙" },
];

type Ws = { id: number; name: string };

export default function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const [ready, setReady] = useState(false);
  const [me, setMe] = useState<{ email: string; dry_run: boolean } | null>(null);
  const [workspaces, setWorkspaces] = useState<Ws[]>([]);
  const [ws, setWs] = useState<string | null>(null);
  const [badges, setBadges] = useState<{ replies: number; tasks: number }>({ replies: 0, tasks: 0 });

  useEffect(() => {
    if (path === "/login" || path.startsWith("/portal/")) return setReady(true);
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    (async () => {
      const [m, list] = await Promise.all([api("/api/auth/me"), api<Ws[]>("/api/workspaces")]);
      setMe(m);
      setWorkspaces(list);
      let current = getWorkspaceId();
      if (!current || !list.find((w) => String(w.id) === current)) {
        current = list[0] ? String(list[0].id) : null;
        if (current) setWorkspaceId(Number(current));
      }
      setWs(current);
      setReady(true);
      try {
        const ov = await api("/api/analytics/overview");
        setBadges({ replies: ov.unhandled_replies, tasks: ov.open_tasks });
      } catch {}
    })().catch(() => setReady(true));
  }, [path, router]);

  if (path === "/login" || path.startsWith("/portal/")) return <>{children}</>;
  if (!ready) return <div className="p-10 text-sm text-gray-500">Loading…</div>;

  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 flex h-screen w-56 shrink-0 flex-col border-r border-gray-200 bg-white">
        <div className="px-4 py-4">
          <div className="text-sm font-bold text-gray-900">AI Cold Outreach</div>
          <select
            className="mt-2 w-full rounded border border-gray-200 bg-gray-50 px-2 py-1 text-xs"
            value={ws ?? ""}
            onChange={(e) => {
              setWorkspaceId(Number(e.target.value));
              window.location.reload();
            }}
            aria-label="Workspace"
          >
            {workspaces.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
          </select>
        </div>
        <nav className="flex-1 space-y-0.5 px-2">
          {NAV.map((n) => {
            const active = n.href === "/" ? path === "/" : path.startsWith(n.href);
            const count = n.badge ? badges[n.badge as keyof typeof badges] : 0;
            return (
              <Link key={n.href} href={n.href} className={cx("flex items-center gap-2 rounded-md px-3 py-2 text-sm", active ? "bg-brand-50 font-medium text-brand-700" : "text-gray-700 hover:bg-gray-50")}>
                <span className="w-4 text-center text-gray-400">{n.icon}</span>
                {n.label}
                {count > 0 && <span className="ml-auto rounded-full bg-brand-600 px-1.5 text-[10px] font-semibold text-white">{count}</span>}
              </Link>
            );
          })}
        </nav>
        <div className="border-t px-4 py-3 text-xs text-gray-500">
          <div className="truncate">{me?.email}</div>
          <button className="mt-1 text-gray-600 hover:underline" onClick={() => { localStorage.removeItem("token"); router.replace("/login"); }}>Sign out</button>
        </div>
      </aside>
      <main className="min-w-0 flex-1">
        {me?.dry_run && (
          <div className="border-b border-yellow-200 bg-yellow-50 px-6 py-2 text-xs text-yellow-900">
            <b>Dry-run mode:</b> no real emails are sent and no paid APIs are called — everything is simulated. Set <code>DRY_RUN=false</code> in the backend <code>.env</code> to go live.
          </div>
        )}
        <div className="mx-auto max-w-7xl px-6 py-6">{children}</div>
      </main>
    </div>
  );
}
