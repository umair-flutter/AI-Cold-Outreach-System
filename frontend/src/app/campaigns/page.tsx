"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Alert, Badge, Button, Card, Empty, Field, Input, Modal, PageHeader, Select } from "@/components/ui";
import { api, fmtDate } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function Campaigns() {
  const router = useRouter();
  const { data } = useApi<any[]>("/api/campaigns");
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [provider, setProvider] = useState("native");
  const [error, setError] = useState("");

  async function create() {
    try {
      const c = await api("/api/campaigns", { method: "POST", json: { name, provider } });
      router.push(`/campaigns/${c.id}`);
    } catch (e: any) { setError(e.message); }
  }

  return (
    <>
      <PageHeader title="Campaigns" desc="3-step sequences (day 0, 3, 7) that stop the moment someone replies." actions={<Button onClick={() => setOpen(true)}>New campaign</Button>} />
      <Card>
        {data?.length ? (
          <table className="tbl">
            <thead><tr><th>Name</th><th>Status</th><th>Sender</th><th>Leads</th><th>Sent</th><th>Replied</th><th>Interested</th><th>Meetings</th><th>Created</th></tr></thead>
            <tbody>
              {data.map((c) => (
                <tr key={c.id}>
                  <td><Link href={`/campaigns/${c.id}`} className="font-medium text-brand-700 hover:underline">{c.name}</Link>{c.pause_reason && <div className="text-xs text-yellow-700">{c.pause_reason}</div>}</td>
                  <td><Badge>{c.status}</Badge></td>
                  <td className="capitalize">{c.provider}</td>
                  <td className="tabular-nums">{Object.values(c.stats.leads_by_status || {}).reduce((a: number, b: any) => a + b, 0)}</td>
                  <td className="tabular-nums">{c.stats.sent}</td>
                  <td className="tabular-nums">{c.stats.replied} <span className="text-gray-400">({c.stats.reply_rate}%)</span></td>
                  <td className="tabular-nums">{c.stats.interested} <span className="text-gray-400">({c.stats.interested_rate}%)</span></td>
                  <td className="tabular-nums">{c.stats.meetings}</td>
                  <td className="text-gray-500">{fmtDate(c.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <Empty>No campaigns yet.</Empty>}
      </Card>
      <Modal open={open} onClose={() => setOpen(false)} title="New campaign">
        <div className="space-y-3">
          <Field label="Name"><Input value={name} onChange={(e) => setName(e.target.value)} placeholder="SaaS founders – US – Q1" autoFocus /></Field>
          <Field label="Send with" hint="Instantly/Smartlead handle warm-up and inbox rotation for you. Built-in sends through your own SMTP inboxes.">
            <Select value={provider} onChange={(e) => setProvider(e.target.value)}>
              <option value="native">Built-in sender (your SMTP inboxes)</option>
              <option value="instantly">Instantly (API v2)</option>
              <option value="smartlead">Smartlead</option>
            </Select>
          </Field>
          {error && <Alert kind="error">{error}</Alert>}
          <div className="flex justify-end"><Button onClick={create} disabled={!name}>Create</Button></div>
        </div>
      </Modal>
    </>
  );
}
