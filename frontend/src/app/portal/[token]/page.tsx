"use client";
import { use, useEffect, useState } from "react";
import { API_URL, fmtDate } from "@/lib/api";

type Portal = {
  client: string;
  brand: { name: string; color: string; logo_url: string };
  totals: Record<string, number>;
  daily: { date: string; sent: number; replied: number; interested: number }[];
  campaigns: { name: string; status: string; contacted: number; replied: number; interested: number; meetings: number; reply_rate: number }[];
  meetings: {
    id: number; contact: string; title: string; company: string; campaign: string; scheduled_for: string | null;
    booked_at: string; source: string; status: string; amount: number; billable: boolean; reply_quote: string; reply_at: string | null;
  }[];
  billing: { rule: "held" | "booked"; due: number; pending: number; no_shows: number; held: number; booked: number };
};

const STATUS_STYLE: Record<string, string> = {
  held: "bg-green-50 text-green-700 ring-green-200",
  booked: "bg-blue-50 text-blue-700 ring-blue-200",
  no_show: "bg-gray-100 text-gray-600 ring-gray-200",
  canceled: "bg-gray-100 text-gray-500 ring-gray-200",
};

const money = (n: number) => `$${n.toLocaleString(undefined, { maximumFractionDigits: 2 })}`;

export default function ClientPortal({ params }: { params: Promise<{ token: string }> }) {
  const { token } = use(params);
  const [data, setData] = useState<Portal | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    fetch(`${API_URL}/portal-data/${encodeURIComponent(token)}`)
      .then(async (r) => (r.ok ? setData(await r.json()) : setError("This report link is not active. Ask your account manager for a new one.")))
      .catch(() => setError("Could not load the report. Please try again in a minute."));
  }, [token]);

  if (error) return <div className="mx-auto max-w-xl p-10 text-center text-sm text-gray-600">{error}</div>;
  if (!data) return <div className="p-10 text-center text-sm text-gray-500">Loading report…</div>;

  const { brand, totals, billing } = data;
  const accent = brand.color || "#2563eb";
  const maxDay = Math.max(1, ...data.daily.map((d) => d.sent + d.replied));

  return (
    <div className="min-h-screen bg-gray-50">
      <header className="border-b bg-white" style={{ borderTop: `4px solid ${accent}` }}>
        <div className="mx-auto flex max-w-6xl items-center gap-3 px-6 py-4">
          {brand.logo_url ? <img src={brand.logo_url} alt={brand.name} className="h-8 w-auto" /> : <div className="text-lg font-semibold" style={{ color: accent }}>{brand.name}</div>}
          <div className="ml-auto text-right">
            <div className="text-xs uppercase tracking-wide text-gray-400">Outbound results for</div>
            <div className="font-medium text-gray-900">{data.client}</div>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
        <section className="grid grid-cols-2 gap-3 md:grid-cols-5">
          {[
            ["Companies contacted", totals.contacted],
            ["Replies", totals.replied, `${totals.reply_rate}% reply rate`],
            ["Interested", totals.interested, `${totals.interested_rate}% of contacted`],
            ["Meetings booked", totals.meetings],
            ["Meetings held", billing.held, billing.no_shows ? `${billing.no_shows} no-show${billing.no_shows > 1 ? "s" : ""}` : undefined],
          ].map(([label, value, sub]) => (
            <div key={String(label)} className="rounded-lg border bg-white p-4">
              <div className="text-xs text-gray-500">{label}</div>
              <div className="mt-1 text-2xl font-semibold tabular-nums text-gray-900">{value ?? 0}</div>
              {sub && <div className="text-xs text-gray-400">{sub}</div>}
            </div>
          ))}
        </section>

        <section className="grid gap-6 lg:grid-cols-3">
          <div className="rounded-lg border bg-white p-5 lg:col-span-2">
            <div className="mb-3 flex items-baseline justify-between">
              <h2 className="font-medium text-gray-900">Last 30 days</h2>
              <div className="flex gap-3 text-xs text-gray-500">
                <span><span className="mr-1 inline-block h-2 w-2 rounded-sm bg-gray-300" />Emails sent</span>
                <span><span className="mr-1 inline-block h-2 w-2 rounded-sm" style={{ background: accent }} />Replies</span>
              </div>
            </div>
            <div className="flex h-32 items-end gap-[3px]">
              {data.daily.map((d) => (
                <div key={d.date} className="flex flex-1 flex-col justify-end" title={`${d.date}: ${d.sent} sent, ${d.replied} replies`}>
                  <div style={{ height: `${(d.replied / maxDay) * 100}%`, background: accent }} className="rounded-t-sm" />
                  <div style={{ height: `${(d.sent / maxDay) * 100}%` }} className="bg-gray-300" />
                </div>
              ))}
            </div>
          </div>

          <div className="rounded-lg border bg-white p-5">
            <h2 className="font-medium text-gray-900">Billing</h2>
            <p className="mt-1 text-xs text-gray-500">
              Pay per meeting — {billing.rule === "held" ? "you are billed only for meetings that actually happen. No-shows are free." : "billed per booked meeting."}
            </p>
            <div className="mt-4 text-xs text-gray-500">Amount due</div>
            <div className="text-3xl font-semibold tabular-nums" style={{ color: accent }}>{money(billing.due)}</div>
            <dl className="mt-4 space-y-1 text-sm">
              <div className="flex justify-between"><dt className="text-gray-500">Held</dt><dd className="tabular-nums">{billing.held}</dd></div>
              <div className="flex justify-between"><dt className="text-gray-500">Booked, upcoming</dt><dd className="tabular-nums">{billing.booked}</dd></div>
              {billing.rule === "held" && billing.pending > 0 && <div className="flex justify-between"><dt className="text-gray-500">Billed once held</dt><dd className="tabular-nums">{money(billing.pending)}</dd></div>}
              <div className="flex justify-between"><dt className="text-gray-500">No-shows (not billed)</dt><dd className="tabular-nums">{billing.no_shows}</dd></div>
            </dl>
          </div>
        </section>

        <section className="rounded-lg border bg-white">
          <h2 className="border-b px-5 py-3 font-medium text-gray-900">Meetings — with proof</h2>
          {data.meetings.length ? (
            <ul className="divide-y">
              {data.meetings.map((m) => (
                <li key={m.id} className="grid gap-2 px-5 py-4 md:grid-cols-[1fr_2fr_auto]">
                  <div>
                    <div className="font-medium text-gray-900">{m.company}</div>
                    <div className="text-sm text-gray-600">{m.contact}{m.title ? `, ${m.title}` : ""}</div>
                    <div className="mt-1 text-xs text-gray-400">{m.scheduled_for ? `Meeting ${fmtDate(m.scheduled_for)}` : `Booked ${fmtDate(m.booked_at)}`} · via {m.source}{m.campaign ? ` · ${m.campaign}` : ""}</div>
                  </div>
                  <div className="text-sm text-gray-700">
                    {m.reply_quote ? (
                      <blockquote className="border-l-2 pl-3 italic" style={{ borderColor: accent }}>“{m.reply_quote}”<div className="mt-1 text-xs not-italic text-gray-400">Their reply, {fmtDate(m.reply_at)}</div></blockquote>
                    ) : <span className="text-xs text-gray-400">Booked directly through the calendar link.</span>}
                  </div>
                  <div className="flex items-start gap-3 md:flex-col md:items-end">
                    <span className={`rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${STATUS_STYLE[m.status] || STATUS_STYLE.booked}`}>{m.status.replace("_", "-")}</span>
                    <span className={`text-sm tabular-nums ${m.billable ? "text-gray-900" : "text-gray-400 line-through"}`}>{money(m.amount)}</span>
                  </div>
                </li>
              ))}
            </ul>
          ) : <div className="px-5 py-8 text-center text-sm text-gray-500">No meetings yet — they appear here the moment one is booked.</div>}
        </section>

        {data.campaigns.length > 0 && (
          <section className="overflow-x-auto rounded-lg border bg-white">
            <h2 className="border-b px-5 py-3 font-medium text-gray-900">Campaigns</h2>
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase text-gray-400"><tr><th className="px-5 py-2">Campaign</th><th>Status</th><th>Contacted</th><th>Replies</th><th>Interested</th><th className="pr-5">Meetings</th></tr></thead>
              <tbody className="divide-y">
                {data.campaigns.map((c) => (
                  <tr key={c.name}><td className="px-5 py-2 font-medium">{c.name}</td><td className="text-gray-500">{c.status}</td><td className="tabular-nums">{c.contacted}</td><td className="tabular-nums">{c.replied} <span className="text-xs text-gray-400">({c.reply_rate}%)</span></td><td className="tabular-nums">{c.interested}</td><td className="pr-5 tabular-nums">{c.meetings}</td></tr>
                ))}
              </tbody>
            </table>
          </section>
        )}

        <footer className="pb-6 text-center text-xs text-gray-400">Live report from {brand.name}. Updated in real time.</footer>
      </main>
    </div>
  );
}
