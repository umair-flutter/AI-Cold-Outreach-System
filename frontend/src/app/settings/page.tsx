"use client";
import { useEffect, useState } from "react";
import { Alert, Badge, Button, Card, Field, Input, PageHeader, Textarea } from "@/components/ui";
import { API_URL, api, fmtDate, getWorkspaceId, setWorkspaceId } from "@/lib/api";
import { useApi } from "@/lib/hooks";

const INTEGRATIONS: { key: string; label: string; hint: string }[] = [
  { key: "anthropic_api_key", label: "Claude (Anthropic) API key", hint: "Writes personal lines and classifies replies. Default AI provider." },
  { key: "openai_api_key", label: "OpenAI API key", hint: "Optional — used as a fallback, or as primary if LLM_PROVIDER=openai." },
  { key: "zerobounce_api_key", label: "ZeroBounce API key", hint: "Email verification (or use NeverBounce)." },
  { key: "neverbounce_api_key", label: "NeverBounce API key", hint: "" },
  { key: "apollo_api_key", label: "Apollo API key", hint: "Find and import leads." },
  { key: "instantly_api_key", label: "Instantly API v2 key", hint: "Sending with warm-up and inbox rotation." },
  { key: "smartlead_api_key", label: "Smartlead API key", hint: "" },
  { key: "hubspot_token", label: "HubSpot private app token", hint: "Scopes: crm.objects.contacts.write, crm.objects.notes.write" },
  { key: "slack_webhook_url", label: "Slack incoming webhook URL", hint: "Alerts for interested replies, meetings, auto-pauses." },
];

export default function Settings() {
  const { data: ws, setData } = useApi("/api/workspace");
  const { data: integ, reload: reloadInteg } = useApi("/api/integrations");
  const { data: audit } = useApi<any[]>("/api/audit");
  const [f, setF] = useState<any>(null);
  const [keys, setKeys] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [newWs, setNewWs] = useState("");
  useEffect(() => { if (ws) setF({ ...ws, price_per_meeting: ws.options?.price_per_meeting ?? "" }); }, [ws]);

  async function saveWs() {
    setMsg(null);
    try {
      const { price_per_meeting, id, ...rest } = f;
      setData(await api("/api/workspace", { method: "PATCH", json: { ...rest, options: { ...(ws.options || {}), price_per_meeting: Number(price_per_meeting || 0) } } }));
      setMsg({ kind: "success", text: "Workspace saved" });
    } catch (e: any) { setMsg({ kind: "error", text: e.message }); }
  }
  async function saveKeys() {
    const body = Object.fromEntries(Object.entries(keys).filter(([, v]) => v !== ""));
    await api("/api/integrations", { method: "PUT", json: body });
    setKeys({}); reloadInteg();
    setMsg({ kind: "success", text: "Integration keys saved (stored encrypted)" });
  }
  async function removeKey(k: string) { await api("/api/integrations", { method: "PUT", json: { [k]: "" } }); reloadInteg(); }
  async function createWs() {
    const w = await api("/api/workspaces", { method: "POST", json: { name: newWs } });
    setWorkspaceId(w.id); window.location.reload();
  }

  if (!f) return <div className="text-sm text-gray-500">Loading…</div>;
  const wid = getWorkspaceId() || f.id;
  const hooks = [
    ["Instantly", `${API_URL}/webhooks/instantly/${wid}?secret=YOUR_WEBHOOK_SECRET`],
    ["Smartlead", `${API_URL}/webhooks/smartlead/${wid}?secret=YOUR_WEBHOOK_SECRET`],
    ["Calendly / Cal.com", `${API_URL}/webhooks/booking/${wid}?secret=YOUR_WEBHOOK_SECRET`],
    ["Generic reply (n8n, Zapier)", `${API_URL}/webhooks/reply/${wid}?secret=YOUR_WEBHOOK_SECRET`],
  ];

  return (
    <>
      <PageHeader title="Settings" desc="Compliance details, what you sell, integrations and webhooks for this workspace." />
      {msg && <div className="mb-4"><Alert kind={msg.kind}>{msg.text}</Alert></div>}
      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="Compliance (CAN-SPAM / GDPR) — required to launch">
          <div className="space-y-3">
            <Field label="Workspace name"><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
            <Field label="Real sender name"><Input value={f.sender_name} onChange={(e) => setF({ ...f, sender_name: e.target.value })} /></Field>
            <Field label="Company name"><Input value={f.company_name} onChange={(e) => setF({ ...f, company_name: e.target.value })} /></Field>
            <Field label="Physical postal address" hint="Added to the footer of every email."><Textarea rows={2} value={f.physical_address} onChange={(e) => setF({ ...f, physical_address: e.target.value })} /></Field>
            <Field label="Email signature"><Textarea rows={3} value={f.signature} onChange={(e) => setF({ ...f, signature: e.target.value })} placeholder={"Sam Lee\nFounder, Growthly"} /></Field>
            <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={f.allow_free_email_domains} onChange={(e) => setF({ ...f, allow_free_email_domains: e.target.checked })} /><span>Allow personal addresses (gmail, yahoo…). <span className="text-gray-500">Off by default: cold email to private individuals isn’t allowed under GDPR — B2B contacts only.</span></span></label>
          </div>
        </Card>
        <Card title="Your offer (used by the AI)">
          <div className="space-y-3">
            <Field label="What you sell, in one or two sentences"><Textarea rows={3} value={f.offer} onChange={(e) => setF({ ...f, offer: e.target.value })} placeholder="We book 10+ qualified sales meetings a month for B2B SaaS teams, paid per meeting." /></Field>
            <Field label="Ideal customer profile" hint="Used to score each lead 0–100."><Textarea rows={3} value={f.icp_description} onChange={(e) => setF({ ...f, icp_description: e.target.value })} placeholder="B2B SaaS, 20–200 employees, US/UK, has a sales team" /></Field>
            <Field label="Booking link" hint="Available as {{booking_link}}; clicks are tracked."><Input value={f.booking_url} onChange={(e) => setF({ ...f, booking_url: e.target.value })} placeholder="https://cal.com/you/15min" /></Field>
            <Field label="Price per booked meeting ($)" hint="Default billable amount for the Meetings report."><Input type="number" value={f.price_per_meeting} onChange={(e) => setF({ ...f, price_per_meeting: e.target.value })} /></Field>
          </div>
          <div className="mt-4 flex justify-end"><Button onClick={saveWs}>Save workspace</Button></div>
        </Card>

        <Card title="Integrations" className="lg:col-span-2">
          {integ?.dry_run && <div className="mb-3"><Alert kind="warn">Dry-run is on — keys are saved but not used until <code>DRY_RUN=false</code>.</Alert></div>}
          <div className="grid gap-3 md:grid-cols-2">
            {INTEGRATIONS.map((i) => (
              <Field key={i.key} label={i.label} hint={i.hint}>
                <div className="flex gap-2">
                  <Input type="password" autoComplete="off" value={keys[i.key] ?? ""} placeholder={integ?.configured?.[i.key] ? "•••••••• (configured)" : "not set"} onChange={(e) => setKeys({ ...keys, [i.key]: e.target.value })} />
                  {integ?.configured?.[i.key] && <Button variant="ghost" size="sm" onClick={() => removeKey(i.key)}>Remove</Button>}
                </div>
              </Field>
            ))}
          </div>
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="secondary" onClick={async () => { const r = await api("/api/integrations/test-slack", { method: "POST" }); setMsg({ kind: r.ok ? "success" : "error", text: r.ok ? "Slack test sent" : r.note || "Slack not configured" }); }}>Test Slack</Button>
            <Button onClick={saveKeys} disabled={!Object.values(keys).some(Boolean)}>Save keys</Button>
          </div>
        </Card>

        <Card title="Webhooks — paste these into each tool" className="lg:col-span-2">
          <p className="mb-3 text-xs text-gray-500">Replace YOUR_WEBHOOK_SECRET with the <code>WEBHOOK_SECRET</code> from the backend .env. The backend must be reachable from the internet (deploy it, or use a tunnel while testing).</p>
          <ul className="space-y-2 text-sm">{hooks.map(([name, url]) => (
            <li key={name} className="flex flex-wrap items-center gap-2"><span className="w-48 font-medium">{name}</span><code className="flex-1 break-all rounded bg-gray-100 px-2 py-1 text-xs">{url}</code><Button size="sm" variant="ghost" onClick={() => navigator.clipboard.writeText(url)}>Copy</Button></li>
          ))}</ul>
        </Card>

        <Card title="Workspaces (one per client)">
          <p className="mb-3 text-sm text-gray-600">Agencies: give each client their own workspace with its own leads, inboxes, keys and reports. Switch in the sidebar.</p>
          <div className="flex gap-2"><Input value={newWs} onChange={(e) => setNewWs(e.target.value)} placeholder="Client name" /><Button onClick={createWs} disabled={!newWs}>Create</Button></div>
        </Card>

        <Card title="Audit log">
          <ul className="max-h-72 space-y-1 overflow-auto text-xs">
            {audit?.map((a) => <li key={a.id} className="flex gap-2"><span className="w-28 shrink-0 text-gray-400">{fmtDate(a.created_at)}</span><Badge color="gray">{a.action}</Badge><span className="truncate text-gray-600">{a.actor}</span></li>)}
          </ul>
        </Card>
      </div>
    </>
  );
}
