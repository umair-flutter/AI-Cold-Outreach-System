"use client";
import Link from "next/link";
import { Badge, BarChart, Card, Empty, PageHeader, Stat } from "@/components/ui";
import { useApi } from "@/lib/hooks";

export default function Dashboard() {
  const { data: ov } = useApi("/api/analytics/overview");
  const { data: ready } = useApi("/api/workspace/readiness");
  const t = ov?.totals;
  const required = ready?.items?.filter((i: any) => !i.optional) ?? [];
  const done = required.filter((i: any) => i.ok).length;

  return (
    <>
      <PageHeader title="Dashboard" desc="Sent, replies, interested and booked meetings across all campaigns." />

      {ready && done < required.length && (
        <Card title={`Setup checklist — ${done}/${required.length} done`} className="mb-5">
          <ul className="grid gap-2 sm:grid-cols-2">
            {ready.items.map((i: any) => (
              <li key={i.key} className="flex items-center gap-2 text-sm">
                <span className={i.ok ? "text-green-600" : i.optional ? "text-gray-300" : "text-red-500"}>{i.ok ? "✔" : "●"}</span>
                <span className={i.ok ? "text-gray-500 line-through" : ""}>{i.label}</span>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-xs text-gray-500">Finish these in <Link className="text-brand-600 underline" href="/settings">Settings</Link> and <Link className="text-brand-600 underline" href="/deliverability">Deliverability</Link>. Warm new inboxes for 2–3 weeks before sending.</p>
        </Card>
      )}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
        <Stat label="Emails sent" value={t?.sent ?? "—"} sub={`${t?.contacted ?? 0} people`} />
        <Stat label="Opened" value={t?.opened ?? "—"} sub={`${t?.open_rate ?? 0}%`} />
        <Stat label="Replied" value={t?.replied ?? "—"} sub={`${t?.reply_rate ?? 0}% reply rate`} />
        <Stat label="Interested" value={t?.interested ?? "—"} sub={`${t?.interested_rate ?? 0}%`} />
        <Stat label="Meetings" value={t?.meetings ?? "—"} sub={`${t?.meeting_rate ?? 0}%`} />
        <Stat label="Bounced" value={t?.bounced ?? "—"} sub={`${t?.bounce_rate ?? 0}% (keep < 3%)`} />
      </div>

      <div className="mt-5 grid gap-5 lg:grid-cols-3">
        <Card title="Activity" className="lg:col-span-2">
          {ov ? <BarChart data={ov.daily} keys={[{ key: "sent", color: "#93b4fb", label: "Sent" }, { key: "replied", color: "#2955e0", label: "Replied" }, { key: "interested", color: "#16a34a", label: "Interested" }]} /> : <Empty>Loading…</Empty>}
        </Card>
        <Card title="Needs attention">
          <ul className="space-y-3 text-sm">
            <li className="flex justify-between"><Link href="/inbox" className="text-brand-600 hover:underline">Replies to handle</Link><b>{ov?.unhandled_replies ?? 0}</b></li>
            <li className="flex justify-between"><Link href="/tasks" className="text-brand-600 hover:underline">Tasks due (LinkedIn, follow-ups)</Link><b>{ov?.open_tasks ?? 0}</b></li>
            <li className="flex justify-between"><Link href="/leads?status=personalized" className="text-brand-600 hover:underline">Personalised leads ready</Link><b>{ov?.leads_by_status?.personalized ?? 0}</b></li>
            <li className="flex justify-between"><Link href="/leads?status=new" className="text-brand-600 hover:underline">Leads not verified yet</Link><b>{ov?.leads_by_status?.new ?? 0}</b></li>
          </ul>
        </Card>
      </div>

      <Card title="Campaigns" className="mt-5" actions={<Link href="/campaigns" className="text-sm text-brand-600 hover:underline">All campaigns →</Link>}>
        {ov?.campaigns?.length ? (
          <table className="tbl">
            <thead><tr><th>Campaign</th><th>Status</th><th>Sent</th><th>Replied</th><th>Interested</th><th>Interested rate</th><th>Meetings</th><th>Bounce</th></tr></thead>
            <tbody>
              {ov.campaigns.map((c: any) => (
                <tr key={c.id}>
                  <td><Link className="font-medium text-brand-700 hover:underline" href={`/campaigns/${c.id}`}>{c.name}</Link></td>
                  <td><Badge>{c.status}</Badge></td>
                  <td className="tabular-nums">{c.sent}</td>
                  <td className="tabular-nums">{c.replied} <span className="text-gray-400">({c.reply_rate}%)</span></td>
                  <td className="tabular-nums">{c.interested}</td>
                  <td className="tabular-nums">{c.interested_rate}%</td>
                  <td className="tabular-nums">{c.meetings}</td>
                  <td className={c.bounce_rate > 3 ? "text-red-600 tabular-nums" : "tabular-nums"}>{c.bounce_rate}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <Empty>No campaigns yet. <Link href="/leads" className="text-brand-600 underline">Import leads</Link> to get started.</Empty>}
      </Card>
    </>
  );
}
