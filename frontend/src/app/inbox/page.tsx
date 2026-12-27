"use client";
import { useState } from "react";
import { Alert, Badge, Button, Card, Empty, Field, Input, Modal, PageHeader, Select, Textarea, cx } from "@/components/ui";
import { api, fmtDate } from "@/lib/api";
import { useApi } from "@/lib/hooks";

const LABELS = ["interested", "not_now", "not_interested", "unsubscribe", "out_of_office", "wrong_person", "bounce", "other"];

export default function Inbox() {
  const [label, setLabel] = useState("");
  const [handled, setHandled] = useState<"false" | "true" | "">("false");
  const { data, reload } = useApi(`/api/replies?${label ? `label=${label}&` : ""}${handled ? `handled=${handled}` : ""}`);
  const [sel, setSel] = useState<any>(null);
  const [paste, setPaste] = useState(false);

  async function patch(id: number, body: any) {
    const r = await api(`/api/replies/${id}`, { method: "PATCH", json: body });
    setSel(r);
    reload();
  }

  const items = data?.items ?? [];
  const counts = data?.unhandled_counts ?? {};
  return (
    <>
      <PageHeader title="Replies" desc="Every reply stops the sequence. AI labels it; interested leads go to HubSpot and Slack." actions={<Button variant="secondary" onClick={() => setPaste(true)}>Paste a reply</Button>} />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        {["", ...LABELS].map((l) => (
          <button key={l || "all"} onClick={() => setLabel(l)} className={cx("rounded-full border px-3 py-1 text-xs", label === l ? "border-brand-600 bg-brand-50 text-brand-700" : "border-gray-200 bg-white text-gray-600")}>
            {l ? l.replace(/_/g, " ") : "all"} {l && counts[l] ? <b>({counts[l]})</b> : null}
          </button>
        ))}
        <Select className="ml-auto w-40" value={handled} onChange={(e) => setHandled(e.target.value as any)}>
          <option value="false">To handle</option><option value="true">Handled</option><option value="">All</option>
        </Select>
      </div>
      <div className="grid gap-4 lg:grid-cols-[380px_1fr]">
        <Card>
          {items.length ? (
            <ul className="-m-4 divide-y">
              {items.map((r: any) => (
                <li key={r.id} onClick={() => setSel(r)} className={cx("cursor-pointer px-4 py-3 hover:bg-gray-50", sel?.id === r.id && "bg-brand-50")}>
                  <div className="flex justify-between gap-2"><span className="truncate font-medium">{r.lead?.name || r.from_email}</span><Badge>{r.label}</Badge></div>
                  <div className="truncate text-xs text-gray-500">{r.lead?.company} · {fmtDate(r.received_at)}</div>
                  <div className="mt-1 line-clamp-2 text-xs text-gray-600">{r.summary || r.body}</div>
                </li>
              ))}
            </ul>
          ) : <Empty>No replies here.</Empty>}
        </Card>
        <Card>
          {sel ? <ReplyDetail r={sel} onPatch={(b) => patch(sel.id, b)} /> : <Empty>Select a reply.</Empty>}
        </Card>
      </div>
      <PasteModal open={paste} onClose={() => setPaste(false)} onDone={reload} />
    </>
  );
}

function ReplyDetail({ r, onPatch }: { r: any; onPatch: (b: any) => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="space-y-4 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="font-semibold">{r.lead?.name || r.from_email}</div>
          <div className="text-xs text-gray-500">{r.from_email}{r.lead && ` · ${r.lead.title} at ${r.lead.company}`}</div>
        </div>
        <div className="flex items-center gap-2">
          <Select className="w-44" value={r.label} onChange={(e) => onPatch({ label: e.target.value })} aria-label="Label">
            {LABELS.map((l) => <option key={l} value={l}>{l.replace(/_/g, " ")}</option>)}
          </Select>
          <Button size="sm" variant={r.handled ? "secondary" : "primary"} onClick={() => onPatch({ handled: !r.handled })}>{r.handled ? "Mark unhandled" : "Mark handled"}</Button>
        </div>
      </div>
      <div className="flex flex-wrap gap-2 text-xs text-gray-500">
        <span>AI confidence {Math.round(r.confidence * 100)}%</span>
        {r.crm_synced && <Badge color="green">in HubSpot</Badge>}
        {r.return_date && <span>Back: {r.return_date}</span>}
        {r.referral_email && <span>Referred: {r.referral_email} (added as a new lead)</span>}
      </div>
      {r.summary && <Alert kind="info">{r.summary}</Alert>}
      <div><div className="mb-1 font-medium">{r.subject}</div><pre className="whitespace-pre-wrap rounded border bg-gray-50 p-3 font-sans">{r.body}</pre></div>
      {r.suggested_response && (
        <div>
          <div className="mb-1 flex items-center justify-between text-xs font-semibold uppercase text-gray-500">AI-suggested response
            <Button size="sm" variant="ghost" onClick={() => { navigator.clipboard.writeText(r.suggested_response); setCopied(true); }}>{copied ? "Copied" : "Copy"}</Button>
          </div>
          <pre className="whitespace-pre-wrap rounded border border-brand-100 bg-brand-50 p-3 font-sans">{r.suggested_response}</pre>
          <p className="mt-1 text-xs text-gray-500">Reply from your own mailbox so the conversation stays human.</p>
        </div>
      )}
      {r.label === "unsubscribe" && <Alert kind="success">This address is on the do-not-contact list and will never be emailed again.</Alert>}
    </div>
  );
}

function PasteModal({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ from_email: "", subject: "", body: "" });
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState("");
  async function submit() {
    setErr("");
    try { setRes(await api("/api/replies", { method: "POST", json: f })); onDone(); } catch (e: any) { setErr(e.message); }
  }
  return (
    <Modal open={open} onClose={() => { setRes(null); onClose(); }} title="Paste a reply">
      <div className="space-y-3">
        <p className="text-sm text-gray-600">For replies that reached a mailbox the system doesn't sync. It is classified and handled like any other reply.</p>
        <Field label="From email"><Input value={f.from_email} onChange={(e) => setF({ ...f, from_email: e.target.value })} /></Field>
        <Field label="Subject"><Input value={f.subject} onChange={(e) => setF({ ...f, subject: e.target.value })} /></Field>
        <Field label="Body"><Textarea rows={6} value={f.body} onChange={(e) => setF({ ...f, body: e.target.value })} /></Field>
        {err && <Alert kind="error">{err}</Alert>}
        {res && <Alert kind="success">Classified as <b>{res.label.replace(/_/g, " ")}</b>. {res.summary}</Alert>}
        <div className="flex justify-end"><Button onClick={submit} disabled={!f.from_email || !f.body}>Process reply</Button></div>
      </div>
    </Modal>
  );
}
