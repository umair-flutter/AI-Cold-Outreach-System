"use client";
import { useState } from "react";
import { Alert, Badge, Button, Card, Empty, Field, Input, Modal, PageHeader } from "@/components/ui";
import { api, fmtDate } from "@/lib/api";
import { useApi } from "@/lib/hooks";

const Check = ({ ok }: { ok: boolean }) => <span className={ok ? "text-green-600" : "text-red-500"}>{ok ? "✔" : "✘"}</span>;

export default function Deliverability() {
  const { data: inboxes, reload: reloadInboxes } = useApi<any[]>("/api/inboxes");
  const { data: domains, reload: reloadDomains } = useApi<any[]>("/api/domains");
  const [addInbox, setAddInbox] = useState(false);
  const [domain, setDomain] = useState({ domain: "", dkim_selector: "", is_primary_domain: false });
  const [checking, setChecking] = useState<number | null>(null);
  const [msg, setMsg] = useState<{ kind: "success" | "error"; text: string } | null>(null);

  async function addDomain() {
    setMsg(null);
    try { await api("/api/domains", { method: "POST", json: domain }); setDomain({ domain: "", dkim_selector: "", is_primary_domain: false }); reloadDomains(); }
    catch (e: any) { setMsg({ kind: "error", text: e.message }); }
  }
  async function recheck(id: number) { setChecking(id); await api(`/api/domains/${id}/check`, { method: "POST" }); setChecking(null); reloadDomains(); }
  async function toggleInbox(i: any) { await api(`/api/inboxes/${i.id}`, { method: "PATCH", json: { is_active: !i.is_active, paused_reason: "" } }); reloadInboxes(); }
  async function testInbox(i: any) {
    const to = prompt("Send a test email to:");
    if (!to) return;
    try { const r = await api(`/api/inboxes/${i.id}/test`, { method: "POST", json: { to } }); setMsg({ kind: "success", text: r.dry_run ? "Dry-run: test simulated (nothing sent)" : "Test email sent" }); }
    catch (e: any) { setMsg({ kind: "error", text: e.message }); }
  }

  return (
    <>
      <PageHeader title="Deliverability" desc="Send only from 2–3 secondary domains (never your main domain), with SPF, DKIM and DMARC passing and inboxes warmed for 2–3 weeks." />
      {msg && <div className="mb-4"><Alert kind={msg.kind}>{msg.text}</Alert></div>}

      <Card title="Domains" className="mb-5">
        <div className="mb-4 grid gap-2 sm:grid-cols-[1fr_160px_auto_auto] sm:items-end">
          <Field label="Domain"><Input value={domain.domain} onChange={(e) => setDomain({ ...domain, domain: e.target.value })} placeholder="trygrowthly.com" /></Field>
          <Field label="DKIM selector (optional)"><Input value={domain.dkim_selector} onChange={(e) => setDomain({ ...domain, dkim_selector: e.target.value })} placeholder="google" /></Field>
          <label className="flex items-center gap-2 pb-2 text-xs"><input type="checkbox" checked={domain.is_primary_domain} onChange={(e) => setDomain({ ...domain, is_primary_domain: e.target.checked })} />This is my main domain (block sending)</label>
          <Button onClick={addDomain} disabled={!domain.domain}>Add & check</Button>
        </div>
        {domains?.length ? (
          <table className="tbl">
            <thead><tr><th>Domain</th><th>MX</th><th>SPF</th><th>DKIM</th><th>DMARC</th><th>Blacklist</th><th>Checked</th><th></th></tr></thead>
            <tbody>
              {domains.map((d) => (
                <tr key={d.id}>
                  <td className="font-medium">{d.domain} {d.is_primary_domain && <Badge color="red">main domain — don’t send</Badge>}
                    {d.details?.advice?.length > 0 && <ul className="mt-1 list-disc pl-4 text-xs font-normal text-gray-600">{d.details.advice.map((a: string) => <li key={a}>{a}</li>)}</ul>}
                  </td>
                  <td><Check ok={d.mx_ok} /></td><td><Check ok={d.spf_ok} /></td><td><Check ok={d.dkim_ok} /></td><td><Check ok={d.dmarc_ok} /></td><td><Check ok={!d.blacklisted} /></td>
                  <td className="text-xs text-gray-500">{fmtDate(d.last_checked_at)}</td>
                  <td><Button size="sm" variant="secondary" disabled={checking === d.id} onClick={() => recheck(d.id)}>{checking === d.id ? "…" : "Re-check"}</Button></td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <Empty>Add your sending domains to check SPF/DKIM/DMARC. Domains are re-checked daily; inboxes on a blacklisted domain are paused automatically.</Empty>}
      </Card>

      <Card title="Sending inboxes" actions={<Button size="sm" onClick={() => setAddInbox(true)}>Add inbox</Button>}>
        {inboxes?.length ? (
          <table className="tbl">
            <thead><tr><th>Inbox</th><th>Sent today</th><th>Today’s cap</th><th>Warm-up</th><th>Reply sync</th><th>Status</th><th></th></tr></thead>
            <tbody>
              {inboxes.map((i) => (
                <tr key={i.id}>
                  <td className="font-medium">{i.email}<div className="text-xs font-normal text-gray-500">{i.from_name} · {i.smtp_host || i.provider}</div></td>
                  <td className="tabular-nums">{i.sent_today}</td>
                  <td className="tabular-nums">{i.effective_cap}<span className="text-gray-400"> / {i.daily_cap}</span></td>
                  <td className="text-xs">{i.warmup_started_at ? `ramping since ${fmtDate(i.warmup_started_at)}` : "—"}</td>
                  <td className="text-xs">{i.imap_host ? <Badge color="green">IMAP</Badge> : <span className="text-gray-400">webhook only</span>}</td>
                  <td>{i.is_active ? <Badge color="green">active</Badge> : <Badge color="red">{i.paused_reason || "paused"}</Badge>}</td>
                  <td className="whitespace-nowrap"><Button size="sm" variant="secondary" onClick={() => testInbox(i)}>Test</Button> <Button size="sm" variant="ghost" onClick={() => toggleInbox(i)}>{i.is_active ? "Pause" : "Activate"}</Button></td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <Empty>Only needed for the built-in sender. With Instantly or Smartlead, connect inboxes there.</Empty>}
      </Card>
      <InboxModal open={addInbox} onClose={() => setAddInbox(false)} onDone={() => { setAddInbox(false); reloadInboxes(); reloadDomains(); }} />
    </>
  );
}

function InboxModal({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ email: "", from_name: "", smtp_host: "smtp.gmail.com", smtp_port: 587, smtp_username: "", smtp_password: "", imap_host: "imap.gmail.com", imap_port: 993, daily_cap: 30, in_warmup: true });
  const [err, setErr] = useState("");
  const set = (k: string, v: any) => setF({ ...f, [k]: v });
  async function save() {
    setErr("");
    try { await api("/api/inboxes", { method: "POST", json: f }); onDone(); } catch (e: any) { setErr(e.message); }
  }
  return (
    <Modal open={open} onClose={onClose} title="Add sending inbox" wide>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Email address"><Input value={f.email} onChange={(e) => set("email", e.target.value)} placeholder="sam@trygrowthly.com" /></Field>
        <Field label="From name (a real person)"><Input value={f.from_name} onChange={(e) => set("from_name", e.target.value)} /></Field>
        <Field label="SMTP host"><Input value={f.smtp_host} onChange={(e) => set("smtp_host", e.target.value)} /></Field>
        <Field label="SMTP port"><Input type="number" value={f.smtp_port} onChange={(e) => set("smtp_port", Number(e.target.value))} /></Field>
        <Field label="Username (blank = email)"><Input value={f.smtp_username} onChange={(e) => set("smtp_username", e.target.value)} /></Field>
        <Field label="Password / app password" hint="Stored encrypted."><Input type="password" value={f.smtp_password} onChange={(e) => set("smtp_password", e.target.value)} /></Field>
        <Field label="IMAP host (for reply detection)"><Input value={f.imap_host} onChange={(e) => set("imap_host", e.target.value)} /></Field>
        <Field label="IMAP port"><Input type="number" value={f.imap_port} onChange={(e) => set("imap_port", Number(e.target.value))} /></Field>
        <Field label="Daily cap" hint="30 or less recommended."><Input type="number" min={1} max={50} value={f.daily_cap} onChange={(e) => set("daily_cap", Number(e.target.value))} /></Field>
        <label className="flex items-center gap-2 self-end pb-2 text-sm"><input type="checkbox" checked={f.in_warmup} onChange={(e) => set("in_warmup", e.target.checked)} />New inbox — ramp volume (5/day, +5 each week)</label>
      </div>
      {err && <div className="mt-3"><Alert kind="error">{err}</Alert></div>}
      <div className="mt-4 flex justify-end"><Button onClick={save} disabled={!f.email}>Add inbox</Button></div>
    </Modal>
  );
}
