"use client";
import { ReactNode, useEffect } from "react";
import type { Job } from "@/lib/hooks";

export function cx(...c: (string | false | null | undefined)[]) {
  return c.filter(Boolean).join(" ");
}

type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "danger" | "ghost"; size?: "sm" | "md" };
export function Button({ variant = "primary", size = "md", className, ...p }: BtnProps) {
  return (
    <button
      {...p}
      className={cx(
        "inline-flex items-center justify-center gap-1.5 rounded-md font-medium transition disabled:opacity-50 disabled:cursor-not-allowed",
        size === "sm" ? "px-2.5 py-1 text-xs" : "px-3.5 py-2 text-sm",
        variant === "primary" && "bg-brand-600 text-white hover:bg-brand-700",
        variant === "secondary" && "border border-gray-300 bg-white text-gray-800 hover:bg-gray-50",
        variant === "danger" && "bg-red-600 text-white hover:bg-red-700",
        variant === "ghost" && "text-gray-600 hover:bg-gray-100",
        className
      )}
    />
  );
}

export function Card({ title, actions, children, className }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cx("rounded-lg border border-gray-200 bg-white", className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between border-b border-gray-100 px-4 py-3">
          <h2 className="text-sm font-semibold text-gray-900">{title}</h2>
          <div className="flex gap-2">{actions}</div>
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

const BADGE: Record<string, string> = {
  green: "bg-green-50 text-green-700 ring-green-600/20",
  red: "bg-red-50 text-red-700 ring-red-600/20",
  yellow: "bg-yellow-50 text-yellow-800 ring-yellow-600/20",
  blue: "bg-blue-50 text-blue-700 ring-blue-600/20",
  gray: "bg-gray-50 text-gray-600 ring-gray-500/20",
  purple: "bg-purple-50 text-purple-700 ring-purple-600/20",
};
export const STATUS_COLOR: Record<string, string> = {
  new: "gray", verified: "blue", researched: "blue", personalized: "purple", in_campaign: "blue",
  invalid: "red", risky: "yellow", bounced: "red", unsubscribed: "red", replied: "green", interested: "green",
  draft: "gray", review: "yellow", approved: "blue", active: "green", paused: "yellow", completed: "gray",
  pending: "gray", stopped: "gray", not_now: "yellow", not_interested: "gray", unsubscribe: "red",
  out_of_office: "gray", wrong_person: "yellow", bounce: "red", other: "gray", open: "blue", done: "green",
  skipped: "gray", booked: "green", held: "green", no_show: "red", canceled: "gray", queued: "gray",
  running: "blue", failed: "red",
};
export function Badge({ children, color }: { children: ReactNode; color?: string }) {
  const c = color || STATUS_COLOR[String(children)] || "gray";
  return <span className={cx("inline-flex items-center rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset", BADGE[c])}>{String(children).replace(/_/g, " ")}</span>;
}

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs font-medium text-gray-700">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-gray-500">{hint}</span>}
    </label>
  );
}
const inputCls = "w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-1 focus:ring-brand-500";
export const Input = (p: React.InputHTMLAttributes<HTMLInputElement>) => <input {...p} className={cx(inputCls, p.className)} />;
export const Textarea = (p: React.TextareaHTMLAttributes<HTMLTextAreaElement>) => <textarea {...p} className={cx(inputCls, "font-[inherit]", p.className)} />;
export const Select = (p: React.SelectHTMLAttributes<HTMLSelectElement>) => <select {...p} className={cx(inputCls, "bg-white", p.className)} />;

export function Stat({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="rounded-lg border border-gray-200 bg-white p-4">
      <div className="text-xs font-medium text-gray-500">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums text-gray-900">{value}</div>
      {sub && <div className="mt-0.5 text-xs text-gray-500">{sub}</div>}
    </div>
  );
}

export function Modal({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/30 p-6" onClick={onClose}>
      <div className={cx("mt-10 w-full rounded-lg bg-white shadow-xl", wide ? "max-w-4xl" : "max-w-lg")} onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between border-b px-5 py-3">
          <h3 className="font-semibold">{title}</h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-700" aria-label="Close">✕</button>
        </div>
        <div className="p-5">{children}</div>
      </div>
    </div>
  );
}

export function Alert({ kind = "info", children }: { kind?: "info" | "error" | "success" | "warn"; children: ReactNode }) {
  const c = { info: "bg-blue-50 text-blue-800 border-blue-200", error: "bg-red-50 text-red-800 border-red-200", success: "bg-green-50 text-green-800 border-green-200", warn: "bg-yellow-50 text-yellow-900 border-yellow-200" }[kind];
  return <div className={cx("rounded-md border px-3 py-2 text-sm", c)}>{children}</div>;
}

export function JobBar({ job, label }: { job: Job | null; label?: string }) {
  if (!job) return null;
  const pct = job.total ? Math.round((100 * job.progress) / job.total) : job.status === "done" ? 100 : 5;
  return (
    <div className="rounded-md border border-gray-200 bg-gray-50 p-3 text-sm">
      <div className="mb-1 flex justify-between">
        <span>{label || job.job_type}: <Badge>{job.status}</Badge></span>
        <span className="tabular-nums text-gray-500">{job.progress}/{job.total || "?"}</span>
      </div>
      <div className="h-1.5 rounded bg-gray-200"><div className="h-1.5 rounded bg-brand-600 transition-all" style={{ width: `${pct}%` }} /></div>
      {job.status === "done" && job.result && <div className="mt-1 text-xs text-gray-600">{Object.entries(job.result).map(([k, v]) => `${k.replace(/_/g, " ")}: ${v}`).join(" · ")}</div>}
      {job.error && <div className="mt-1 text-xs text-red-600">{job.error}</div>}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="py-10 text-center text-sm text-gray-500">{children}</div>;
}

export function PageHeader({ title, desc, actions }: { title: string; desc?: string; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold text-gray-900">{title}</h1>
        {desc && <p className="mt-0.5 text-sm text-gray-500">{desc}</p>}
      </div>
      <div className="flex flex-wrap gap-2">{actions}</div>
    </div>
  );
}

/** Minimal dependency-free bar chart. */
export function BarChart({ data, keys }: { data: Record<string, any>[]; keys: { key: string; color: string; label: string }[] }) {
  const max = Math.max(1, ...data.flatMap((d) => keys.map((k) => d[k.key] || 0)));
  return (
    <div>
      <div className="flex h-40 items-end gap-[2px]">
        {data.map((d) => (
          <div key={d.date} className="group relative flex h-full flex-1 items-end gap-[1px]" title={`${d.date}\n${keys.map((k) => `${k.label}: ${d[k.key]}`).join("\n")}`}>
            {keys.map((k) => (
              <div key={k.key} className="flex-1 rounded-t-sm" style={{ height: `${(100 * (d[k.key] || 0)) / max}%`, background: k.color, minHeight: d[k.key] ? 2 : 0 }} />
            ))}
          </div>
        ))}
      </div>
      <div className="mt-2 flex gap-4 text-xs text-gray-600">
        {keys.map((k) => <span key={k.key} className="flex items-center gap-1"><span className="h-2 w-2 rounded-sm" style={{ background: k.color }} />{k.label}</span>)}
        <span className="ml-auto text-gray-400">last {data.length} days</span>
      </div>
    </div>
  );
}
