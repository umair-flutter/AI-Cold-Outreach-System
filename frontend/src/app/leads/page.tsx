"use client";
import { useEffect, useState } from "react";
import { Alert, Badge, Button, Card, Empty, Field, Input, JobBar, Modal, PageHeader, Select, Textarea } from "@/components/ui";
import { api, download, fmtDate } from "@/lib/api";
import { useApi, useJob } from "@/lib/hooks";

const STATUSES = ["", "new", "verified", "risky", "invalid", "researched", "personalized", "in_campaign", "replied", "interested", "bounced", "unsubscribed"];

export default function Leads() {
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<number[]>([]);
  const [msg, setMsg] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [showImport, setShowImport] = useState(false);
  const [showApollo, setShowApollo] = useState(false);
  const [openLead, setOpenLead] = useState<number | null>(null);
  const [signalsOnly, setSignalsOnly] = useState(false);

  useEffect(() => {
    const s = new URLSearchParams(window.location.search).get("status");
    if (s) setStatus(s);
  }, []);

  const path = `/api/leads?per_page=50&page=${page}${status ? `&status=${status}` : ""}${q ? `&q=${encodeURIComponent(q)}` : ""}${signalsOnly ? "&min_signal=1" : ""}`;
  const { data, reload } = useApi(path);
  const { job, track } = useJob(() => reload());

  async function run(kind: "verify" | "personalize") {
    setMsg(null);
    try {
      track(await api(`/api/leads/${kind}`, { method: "POST", json: { lead_ids: selected } }));
    } catch (e: any) {
      setMsg({ kind: "error", text: e.message });
    }
  }

  const items = data?.items ?? [];
  const allChecked = items.length > 0 && items.every((l: any) => selected.includes(l.id));
  const counts = data?.status_counts ?? {};

  return (
    <>
      <PageHeader
        title="Leads"
        desc="Import → verify → research the website → AI writes a personal opener. Bad addresses are removed before anything is sent."
        actions={<>
          <Button variant="secondary" onClick={() => download(`/api/leads/export.csv${status ? `?status=${status}` : ""}`, "leads.csv")}>Export CSV</Button>
          <Button variant="secondary" onClick={() => setShowApollo(true)}>Find in Apollo</Button>
          <Button onClick={() => setShowImport(true)}>Import CSV</Button>
        </>}
      />

      <div className="mb-4 flex flex-wrap gap-2">
        {STATUSES.map((s) => (
          <button key={s || "all"} onClick={() => { setStatus(s); setPage(1); }}
            className={`rounded-full border px-3 py-1 text-xs ${status === s ? "border-brand-600 bg-brand-50 text-brand-700" : "border-gray-200 bg-white text-gray-600"}`}>
            {s ? s.replace("_", " ") : "all"} {s && counts[s] ? <span className="text-gray-400">({counts[s]})</span> : null}
          </button>
        ))}
        <button onClick={() => { setSignalsOnly(!signalsOnly); setPage(1); }} title="Leads whose website shows hiring, funding, a launch or expansion"
          className={`rounded-full border px-3 py-1 text-xs ${signalsOnly ? "border-amber-500 bg-amber-50 text-amber-800" : "border-gray-200 bg-white text-gray-600"}`}>
          ⚡ buying signals {data?.with_signals ? <span className="text-gray-400">({data.with_signals})</span> : null}
        </button>
      </div>

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Input placeholder="Search name, email, company…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} className="max-w-xs" />
        <span className="text-xs text-gray-500">{selected.length ? `${selected.length} selected` : "Nothing selected = run on all eligible leads"}</span>
        <div className="ml-auto flex gap-2">
          <Button variant="secondary" onClick={() => run("verify")}>Verify emails</Button>
          <Button onClick={() => run("personalize")}>Research + personalise</Button>
        </div>
      </div>
      {msg && <div className="mb-3"><Alert kind={msg.kind}>{msg.text}</Alert></div>}
      {job && <div className="mb-3"><JobBar job={job} /></div>}

      <Card>
        {items.length ? (
          <div className="overflow-x-auto">
            <table className="tbl">
              <thead><tr>
                <th><input type="checkbox" checked={allChecked} onChange={() => setSelected(allChecked ? [] : items.map((l: any) => l.id))} aria-label="Select all" /></th>
                <th>Person</th><th>Company</th><th>Status</th><th>Signals</th><th>Personal line</th><th>ICP</th><th>Quality</th>
              </tr></thead>
              <tbody>
                {items.map((l: any) => (
                  <tr key={l.id} className="cursor-pointer" onClick={() => setOpenLead(l.id)}>
                    <td onClick={(e) => e.stopPropagation()}>
                      <input type="checkbox" checked={selected.includes(l.id)} onChange={() => setSelected(selected.includes(l.id) ? selected.filter((x) => x !== l.id) : [...selected, l.id])} aria-label={`Select ${l.email}`} />
                    </td>
                    <td><div className="font-medium">{l.first_name} {l.last_name}</div><div className="text-xs text-gray-500">{l.email}</div><div className="text-xs text-gray-400">{l.title}</div></td>
                    <td><div>{l.company}</div><div className="text-xs text-gray-400">{l.domain}</div></td>
                    <td><Badge>{l.status}</Badge>{l.verification_reason && <div className="mt-1 max-w-[160px] text-xs text-gray-400">{l.verification_reason}</div>}</td>
                    <td className="max-w-[200px]"><SignalChips lead={l} /></td>
                    <td className="max-w-md text-xs text-gray-700">{l.personal_line || <span className="text-gray-400">{l.research_error || "—"}</span>}</td>
                    <td className="tabular-nums">{l.icp_score ?? "—"}</td>
                    <td>{l.quality_score == null ? "—" : l.quality_score === 100 ? <Badge color="green">ok</Badge> : <Badge color="yellow">{`${l.quality_flags.length} flag${l.quality_flags.length > 1 ? "s" : ""}`}</Badge>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <Empty>No leads here yet. Import a CSV with columns first_name, email, company, website, title.</Empty>}
        {data && data.total > 50 && (
          <div className="mt-3 flex items-center justify-end gap-2 text-sm">
            <Button size="sm" variant="secondary" disabled={page === 1} onClick={() => setPage(page - 1)}>Prev</Button>
            <span className="text-gray-500">Page {page} of {Math.ceil(data.total / 50)}</span>
            <Button size="sm" variant="secondary" disabled={page * 50 >= data.total} onClick={() => setPage(page + 1)}>Next</Button>
          </div>
        )}
      </Card>

      <ImportModal open={showImport} onClose={() => setShowImport(false)} onDone={(j) => { reload(); if (j) track(j); }} />
      <ApolloModal open={showApollo} onClose={() => setShowApollo(false)} onDone={(j) => { reload(); if (j) track(j); }} />
      {openLead && <LeadDrawer id={openLead} onClose={() => { setOpenLead(null); reload(); }} />}
    </>
  );
}

function ImportModal({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: (job: any) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [tags, setTags] = useState("");
  const [verify, setVerify] = useState(true);
  const [result, setResult] = useState<any>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit() {
    if (!file) return;
    setBusy(true); setError("");
    const fd = new FormData();
    fd.append("file", file);
    fd.append("tags", tags);
    fd.append("auto_verify", String(verify));
    try {
      const r = await api("/api/leads/import", { method: "POST", body: fd });
      setResult(r.stats);
      onDone(r.verify_job);
    } catch (e: any) { setError(e.message); } finally { setBusy(false); }
  }

  return (
    <Modal open={open} onClose={() => { setResult(null); onClose(); }} title="Import leads from CSV">
      <div className="space-y-4">
        <p className="text-sm text-gray-600">Columns are detected automatically (first name, last name, email, company, website, title, LinkedIn…). Extra columns become custom fields you can use as <code>{"{{column_name}}"}</code>. Duplicates and do-not-contact addresses are skipped.</p>
        <Field label="CSV file"><input type="file" accept=".csv,text/csv" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="text-sm" /></Field>
        <Field label="Tags (optional, comma separated)"><Input value={tags} onChange={(e) => setTags(e.target.value)} placeholder="saas, q1-list" /></Field>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={verify} onChange={(e) => setVerify(e.target.checked)} /> Verify emails right after import</label>
        {error && <Alert kind="error">{error}</Alert>}
        {result && <Alert kind="success">{Object.entries(result).map(([k, v]) => `${k.replace(/_/g, " ")}: ${v}`).join(" · ")}</Alert>}
        <div className="flex justify-end"><Button onClick={submit} disabled={!file || busy}>{busy ? "Importing…" : "Import"}</Button></div>
      </div>
    </Modal>
  );
}

function ApolloModal({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: (job: any) => void }) {
  const [titles, setTitles] = useState("Head of Growth, VP Marketing");
  const [locations, setLocations] = useState("United States");
  const [sizes, setSizes] = useState("11,50|51,200");
  const [keywords, setKeywords] = useState("");
  const [perPage, setPerPage] = useState(25);
  const [result, setResult] = useState<any>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const split = (s: string, sep = ",") => s.split(sep).map((x) => x.trim()).filter(Boolean);

  async function submit() {
    setBusy(true); setError("");
    try {
      const r = await api("/api/leads/apollo", { method: "POST", json: {
        person_titles: split(titles), person_locations: split(locations), organization_num_employees_ranges: split(sizes, "|"),
        q_keywords: keywords, per_page: perPage,
      } });
      setResult(r);
      onDone(r.verify_job);
    } catch (e: any) { setError(e.message); } finally { setBusy(false); }
  }

  return (
    <Modal open={open} onClose={() => { setResult(null); onClose(); }} title="Find leads in Apollo">
      <div className="space-y-3">
        <Field label="Job titles (comma separated)"><Input value={titles} onChange={(e) => setTitles(e.target.value)} /></Field>
        <Field label="Locations"><Input value={locations} onChange={(e) => setLocations(e.target.value)} /></Field>
        <Field label="Company sizes" hint="Ranges separated by |, e.g. 11,50|51,200"><Input value={sizes} onChange={(e) => setSizes(e.target.value)} /></Field>
        <Field label="Keywords"><Input value={keywords} onChange={(e) => setKeywords(e.target.value)} placeholder="logistics software" /></Field>
        <Field label="How many" hint="Revealing emails uses Apollo credits."><Input type="number" min={1} max={100} value={perPage} onChange={(e) => setPerPage(Number(e.target.value))} /></Field>
        {error && <Alert kind="error">{error}</Alert>}
        {result && <Alert kind="success">Found {result.found} people. {Object.entries(result.stats).map(([k, v]) => `${k}: ${v}`).join(" · ")}</Alert>}
        <div className="flex justify-end"><Button onClick={submit} disabled={busy}>{busy ? "Searching…" : "Search & import"}</Button></div>
      </div>
    </Modal>
  );
}

function LeadDrawer({ id, onClose }: { id: number; onClose: () => void }) {
  const { data, reload } = useApi(`/api/leads/${id}`);
  const [line, setLine] = useState("");
  const [pain, setPain] = useState("");
  const [saved, setSaved] = useState(false);
  useEffect(() => { if (data) { setLine(data.lead.personal_line); setPain(data.lead.pain_point); } }, [data]);
  if (!data) return null;
  const l = data.lead;

  async function save() {
    await api(`/api/leads/${id}`, { method: "PATCH", json: { personal_line: line, pain_point: pain } });
    setSaved(true); reload();
  }
  async function exportGdpr() {
    const d = await api(`/api/leads/${id}/gdpr-export`);
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(d, null, 2)], { type: "application/json" }));
    a.download = `gdpr-${l.email}.json`;
    a.click();
  }
  async function erase() {
    if (!confirm(`Permanently erase all data about ${l.email}? Their address stays on the do-not-contact list so they are never emailed again. This cannot be undone.`)) return;
    await api(`/api/leads/${id}?erase=true`, { method: "DELETE" });
    onClose();
  }

  return (
    <Modal open onClose={onClose} title={`${l.first_name} ${l.last_name} — ${l.company}`} wide>
      <div className="grid gap-5 md:grid-cols-2">
        <div className="space-y-3 text-sm">
          <div className="flex flex-wrap gap-2"><Badge>{l.status}</Badge><Badge color="gray">{l.verification_status}</Badge>{l.icp_score != null && <Badge color="purple">{`ICP ${l.icp_score}`}</Badge>}</div>
          <div className="text-gray-600">{l.email} · {l.title}<br /><a className="text-brand-600 underline" href={l.website} target="_blank" rel="noreferrer">{l.website}</a>{l.linkedin_url && <> · <a className="text-brand-600 underline" href={l.linkedin_url} target="_blank" rel="noreferrer">LinkedIn</a></>}</div>
          {l.icp_reason && <div className="text-xs text-gray-500">ICP: {l.icp_reason}</div>}
          {(l.signals?.length > 0 || l.tech_stack?.length > 0) && (
            <div className="rounded-md border border-amber-200 bg-amber-50 p-3 text-xs">
              <div className="mb-1 font-medium text-amber-900">Buying signals{l.signal_score ? ` · score ${l.signal_score}` : ""}{l.site_language ? ` · site language: ${l.site_language}` : ""}</div>
              <ul className="space-y-1">
                {(l.signals || []).map((s: any, i: number) => (
                  <li key={i}><span className="font-medium">{s.label}</span> <span className="text-gray-600">— “{s.evidence}”</span> <span className="text-gray-400">({s.source})</span></li>
                ))}
              </ul>
              {l.tech_stack?.length > 0 && <div className="mt-2 text-gray-700">Tech stack: {l.tech_stack.join(", ")}</div>}
            </div>
          )}
          {l.quality_flags?.length > 0 && <Alert kind="warn">Quality flags: {l.quality_flags.join(", ")}</Alert>}
          <Field label="Personal line"><Textarea rows={3} value={line} onChange={(e) => { setLine(e.target.value); setSaved(false); }} /></Field>
          <Field label="Pain point"><Textarea rows={2} value={pain} onChange={(e) => { setPain(e.target.value); setSaved(false); }} /></Field>
          <div className="flex items-center gap-2"><Button size="sm" onClick={save}>Save</Button>{saved && <span className="text-xs text-green-600">Saved</span>}</div>
          <details className="rounded border bg-gray-50 p-2 text-xs"><summary className="cursor-pointer text-gray-600">Website research ({l.research_text?.length || 0} chars)</summary><pre className="mt-2 whitespace-pre-wrap">{l.research_text || l.research_error || "Not researched yet"}</pre></details>
          <div className="flex gap-2 border-t pt-3">
            <Button size="sm" variant="secondary" onClick={exportGdpr}>GDPR data export</Button>
            <Button size="sm" variant="danger" onClick={erase}>Erase (GDPR)</Button>
          </div>
        </div>
        <div>
          <h4 className="mb-2 text-xs font-semibold uppercase text-gray-500">Timeline</h4>
          {data.timeline.length ? (
            <ol className="space-y-3">
              {data.timeline.map((t: any, i: number) => (
                <li key={i} className={`rounded border p-2 text-xs ${t.type === "reply" ? "border-green-200 bg-green-50" : "bg-white"}`}>
                  <div className="mb-1 flex justify-between text-gray-500"><span>{t.type === "reply" ? <>Reply · <Badge>{t.label}</Badge></> : `Step ${t.step} sent`}</span><span>{fmtDate(t.at)}</span></div>
                  <div className="font-medium">{t.subject}</div>
                  <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap font-sans text-gray-700">{t.body}</pre>
                </li>
              ))}
            </ol>
          ) : <Empty>No emails yet.</Empty>}
        </div>
      </div>
    </Modal>
  );
}


const SIGNAL_ICON: Record<string, string> = { funding: "💰", hiring_sales: "📈", hiring: "🧑‍💼", launch: "🚀", expansion: "🌍", traction: "📊", award: "🏆" };

function shortLabel(label: string) {
  const t = label.replace(/^(Recently|Actively|Has a) /, "").replace(/ \/ growth/, "");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

function SignalChips({ lead }: { lead: any }) {
  const sigs: any[] = lead.signals || [];
  if (!sigs.length) return <span className="text-xs text-gray-400">{lead.signal_score === 0 ? "none" : "—"}</span>;
  return (
    <div className="flex flex-wrap gap-1">
      {sigs.slice(0, 3).map((s, i) => (
        <span key={i} title={`${s.label}: “${s.evidence}”`} className="rounded bg-amber-50 px-1.5 py-0.5 text-[11px] text-amber-900 ring-1 ring-inset ring-amber-200">
          {SIGNAL_ICON[s.type] || "⚡"} {shortLabel(s.label)}
        </span>
      ))}
      {sigs.length > 3 && <span className="text-[11px] text-gray-400">+{sigs.length - 3}</span>}
    </div>
  );
}
