"use client";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Alert, Badge, BarChart, Button, Card, Empty, Field, Input, JobBar, PageHeader, Select, Stat, Textarea, cx } from "@/components/ui";
import { api, fmtDate } from "@/lib/api";
import { useApi, useJob } from "@/lib/hooks";

const TABS = ["Sequence", "Leads", "Review & approve", "Autopilot", "Settings", "Analytics"] as const;
type Tab = (typeof TABS)[number];
const VARS = ["first_name", "company", "title", "personal_line", "pain_point", "pain_point_short", "offer", "sender_name", "sender_company", "booking_link", "signature", "signal", "tech_stack"];

export default function CampaignPage() {
  const { id } = useParams<{ id: string }>();
  const { data: c, reload, setData } = useApi(`/api/campaigns/${id}`);
  const [tab, setTab] = useState<Tab>("Sequence");
  const [msg, setMsg] = useState<{ kind: "success" | "error"; text: string } | null>(null);

  async function act(path: string, ok: string) {
    setMsg(null);
    try {
      const r = await api(`/api/campaigns/${id}/${path}`, { method: "POST" });
      setMsg({ kind: "success", text: typeof r?.launched === "number" ? `${ok}: ${r.launched} leads` : ok });
      reload();
    } catch (e: any) { setMsg({ kind: "error", text: e.message }); }
  }

  if (!c) return <div className="text-sm text-gray-500">Loading…</div>;
  return (
    <>
      <PageHeader
        title={c.name}
        desc={`Sender: ${c.provider} · ${c.steps.length} steps · created ${fmtDate(c.created_at)}${c.approved_by ? ` · approved by ${c.approved_by}` : ""}`}
        actions={<>
          <Badge>{c.status}</Badge>
          {c.status === "approved" && <Button onClick={() => act("launch", "Launched")}>Launch</Button>}
          {c.status === "active" && <Button variant="secondary" onClick={() => act("pause", "Paused")}>Pause</Button>}
          {c.status === "paused" && <Button onClick={() => act("resume", "Resumed")}>Resume</Button>}
          {c.status === "paused" && <Button variant="secondary" onClick={() => act("launch", "New leads launched")}>Launch new leads</Button>}
          <Button variant="ghost" onClick={async () => { const d = await api(`/api/campaigns/${id}/duplicate`, { method: "POST" }); window.location.href = `/campaigns/${d.id}`; }}>Duplicate</Button>
        </>}
      />
      {c.pause_reason && <div className="mb-3"><Alert kind="warn">{c.pause_reason}</Alert></div>}
      {msg && <div className="mb-3"><Alert kind={msg.kind}>{msg.text}</Alert></div>}
      <div className="mb-4 flex gap-1 border-b">
        {TABS.map((t) => (
          <button key={t} onClick={() => setTab(t)} className={cx("-mb-px border-b-2 px-3 py-2 text-sm", tab === t ? "border-brand-600 font-medium text-brand-700" : "border-transparent text-gray-500 hover:text-gray-800")}>{t === "Autopilot" ? "🤖 Autopilot" : t}</button>
        ))}
      </div>
      {tab === "Sequence" && <SequenceTab c={c} onSaved={setData} />}
      {tab === "Leads" && <LeadsTab id={id} />}
      {tab === "Review & approve" && <ReviewTab c={c} onChange={reload} />}
      {tab === "Autopilot" && <AutopilotTab id={id} />}
      {tab === "Settings" && <SettingsTab c={c} onSaved={setData} />}
      {tab === "Analytics" && <AnalyticsTab id={id} />}
    </>
  );
}

function SequenceTab({ c, onSaved }: { c: any; onSaved: (c: any) => void }) {
  const [steps, setSteps] = useState<any[]>(c.steps);
  const [msg, setMsg] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [spam, setSpam] = useState<Record<number, any>>({});
  const locked = !!c.external_id || c.status === "active";
  const upd = (i: number, k: string, v: any) => setSteps(steps.map((s, j) => (j === i ? { ...s, [k]: v } : s)));

  async function save() {
    setMsg(null);
    try {
      onSaved(await api(`/api/campaigns/${c.id}/steps`, { method: "PUT", json: steps }));
      setMsg({ kind: "success", text: "Sequence saved" + (c.status === "approved" ? " — copy changed, please re-approve." : "") });
    } catch (e: any) { setMsg({ kind: "error", text: e.message }); }
  }
  async function check(i: number) {
    const r = await api("/api/campaigns/spam-check", { method: "POST", json: { text: `${steps[i].subject_a}\n${steps[i].body}` } });
    setSpam({ ...spam, [i]: r });
  }
  function add(type: string) {
    const last = steps[steps.length - 1];
    setSteps([...steps, { step_number: steps.length + 1, day_offset: (last?.day_offset ?? 0) + 3, step_type: type, subject_a: "", subject_b: "", body: type === "email" ? "Hi {{first_name}},\n\n\n\n{{signature}}" : type === "linkedin_connect" ? "Connect with a short note mentioning {{company}}" : "", same_thread: true }]);
  }

  return (
    <div className="grid gap-5 lg:grid-cols-[1fr_260px]">
      <div className="space-y-4">
        {locked && <Alert kind="info">This sequence is live. Pause the campaign (or duplicate it) to change the copy.</Alert>}
        {steps.map((s, i) => (
          <Card key={i} title={<span>Step {i + 1} · <span className="font-normal text-gray-500">{s.step_type === "email" ? "Email" : `Manual task: ${s.step_type.replace("_", " ")}`}</span></span>}
            actions={!locked && i > 0 && <Button size="sm" variant="ghost" onClick={() => setSteps(steps.filter((_, j) => j !== i))}>Remove</Button>}>
            <div className="grid gap-3 sm:grid-cols-[120px_1fr]">
              <Field label="Send on day"><Input type="number" min={0} value={s.day_offset} disabled={locked || i === 0} onChange={(e) => upd(i, "day_offset", Number(e.target.value))} /></Field>
              {s.step_type === "email" ? (
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label={i === 0 ? "Subject (A)" : "Subject (blank = reply in same thread)"}><Input value={s.subject_a} disabled={locked} onChange={(e) => upd(i, "subject_a", e.target.value)} /></Field>
                  <Field label="Subject B (optional A/B test)"><Input value={s.subject_b} disabled={locked} onChange={(e) => upd(i, "subject_b", e.target.value)} placeholder="Leave empty for no test" /></Field>
                </div>
              ) : <div />}
            </div>
            <div className="mt-3">
              <Field label={s.step_type === "email" ? "Body" : "Task instructions"} hint={s.step_type === "email" ? "Plain text. {Spin|tax} picks one option per lead. The unsubscribe line and your postal address are added automatically." : "Shows up in Tasks on this day for each lead."}>
                <Textarea rows={s.step_type === "email" ? 8 : 3} value={s.body} disabled={locked} onChange={(e) => upd(i, "body", e.target.value)} />
              </Field>
            </div>
            {s.step_type === "email" && (
              <div className="mt-2 flex items-center gap-3">
                <Button size="sm" variant="secondary" onClick={() => check(i)}>Spam check</Button>
                {spam[i] && <span className={cx("text-xs", spam[i].score >= 80 ? "text-green-700" : "text-yellow-700")}>Score {spam[i].score}/100 · {spam[i].word_count} words{spam[i].warnings.length ? ` · ${spam[i].warnings.join("; ")}` : " · looks clean"}</span>}
              </div>
            )}
          </Card>
        ))}
        {msg && <Alert kind={msg.kind}>{msg.text}</Alert>}
        {!locked && (
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={() => add("email")}>+ Email step</Button>
            <Button variant="secondary" onClick={() => add("linkedin_connect")}>+ LinkedIn connect</Button>
            <Button variant="secondary" onClick={() => add("linkedin_message")}>+ LinkedIn message</Button>
            <Button variant="secondary" onClick={() => add("call")}>+ Call</Button>
            <Button className="ml-auto" onClick={save}>Save sequence</Button>
          </div>
        )}
      </div>
      <Card title="Variables">
        <p className="mb-2 text-xs text-gray-500">Click to copy. Use <code>{"{{name|fallback}}"}</code> for a fallback. Any extra CSV column works too.</p>
        <div className="flex flex-wrap gap-1">
          {VARS.map((v) => <button key={v} onClick={() => navigator.clipboard.writeText(`{{${v}}}`)} className="rounded bg-gray-100 px-2 py-1 font-mono text-xs hover:bg-brand-50">{`{{${v}}}`}</button>)}
        </div>
      </Card>
    </div>
  );
}

function LeadsTab({ id }: { id: string }) {
  const { data, reload } = useApi<any[]>(`/api/campaigns/${id}/leads`);
  const [minIcp, setMinIcp] = useState("");
  const [signalsOnly, setSignalsOnly] = useState(false);
  const [result, setResult] = useState<any>(null);
  async function addAll() {
    setResult(await api(`/api/campaigns/${id}/leads`, { method: "POST", json: { all_personalized: true, min_icp: minIcp ? Number(minIcp) : null, min_signal: signalsOnly ? 1 : null } }));
    reload();
  }
  return (
    <Card title={`Leads in this campaign (${data?.length ?? 0})`} actions={<>
      <Input className="w-36" placeholder="Min ICP score" value={minIcp} onChange={(e) => setMinIcp(e.target.value)} />
      <label className="flex items-center gap-1 text-xs text-gray-600" title="Only leads whose website shows hiring, funding, a launch or expansion"><input type="checkbox" checked={signalsOnly} onChange={(e) => setSignalsOnly(e.target.checked)} /> ⚡ with buying signals only</label>
      <Button onClick={addAll}>Add all personalised leads</Button>
    </>}>
      {result && <div className="mb-3"><Alert kind="success">{Object.entries(result).map(([k, v]) => `${k.replace(/_/g, " ")}: ${v}`).join(" · ")} (max 2 contacts per company; people already in another live campaign are skipped)</Alert></div>}
      {data?.length ? (
        <table className="tbl">
          <thead><tr><th>Lead</th><th>Company</th><th>Status</th><th>Step done</th><th>Next send</th><th>Variant</th><th></th></tr></thead>
          <tbody>
            {data.map((l) => (
              <tr key={l.id}>
                <td>{l.name}<div className="text-xs text-gray-500">{l.email}</div></td>
                <td>{l.company}</td>
                <td><Badge>{l.status}</Badge>{l.stop_reason && <div className="text-xs text-gray-400">{l.stop_reason}</div>}</td>
                <td className="tabular-nums">{l.current_step}</td>
                <td className="text-gray-500">{fmtDate(l.next_send_at)}</td>
                <td>{l.variant}</td>
                <td>{["pending", "active"].includes(l.status) && <Button size="sm" variant="ghost" onClick={async () => { await api(`/api/campaigns/${id}/leads/${l.lead_id}`, { method: "DELETE" }); reload(); }}>Stop</Button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : <Empty>No leads yet. Personalise leads on the Leads page, then add them here.</Empty>}
    </Card>
  );
}

function ReviewTab({ c, onChange }: { c: any; onChange: () => void }) {
  const { data, reload } = useApi(`/api/campaigns/${c.id}/review`);
  const [prompt, setPrompt] = useState(c.personalization_prompt || "");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [idx, setIdx] = useState(0);
  const { job, track } = useJob(() => reload());

  async function regenerate(all: boolean) {
    setBusy(true); setMsg(null);
    try {
      const r = await api(`/api/campaigns/${c.id}/review/regenerate`, { method: "POST", json: { instructions: prompt, apply_to_all: all } });
      if (r.job) track(r.job); else setMsg({ kind: "success", text: `Regenerated ${r.regenerated} sample leads${r.errors ? ` (${r.errors} errors)` : ""}` });
      reload(); onChange();
    } catch (e: any) { setMsg({ kind: "error", text: e.message }); } finally { setBusy(false); }
  }
  async function approve() {
    try { await api(`/api/campaigns/${c.id}/approve`, { method: "POST" }); setMsg({ kind: "success", text: "Approved — you can now launch." }); onChange(); }
    catch (e: any) { setMsg({ kind: "error", text: e.message }); }
  }
  async function resample() { await api(`/api/campaigns/${c.id}/review/sample`, { method: "POST" }); setIdx(0); reload(); }
  async function saveLine(leadId: number, line: string) { await api(`/api/leads/${leadId}`, { method: "PATCH", json: { personal_line: line } }); reload(); }

  if (!data) return <div className="text-sm text-gray-500">Loading…</div>;
  const items = data.items;
  const item = items[idx];
  return (
    <div className="space-y-4">
      {data.blockers?.length > 0 && <Alert kind="error">Before approving: {data.blockers.join(" · ")}</Alert>}
      {data.summary?.total_leads > 0 && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <Stat label="Leads in campaign" value={data.summary.total_leads} />
          <Stat label="Missing personal line" value={data.summary.not_personalized} />
          <Stat label="Flagged by quality check" value={data.summary.flagged} />
          <Stat label="Average ICP fit" value={data.summary.avg_icp} />
        </div>
      )}
      <Card title="Personalisation prompt" actions={<>
        <Button size="sm" variant="secondary" disabled={busy} onClick={() => regenerate(false)}>Regenerate sample</Button>
        <Button size="sm" variant="secondary" disabled={busy} onClick={() => regenerate(true)}>Regenerate all leads</Button>
      </>}>
        <Textarea rows={3} value={prompt} onChange={(e) => setPrompt(e.target.value)} placeholder="Extra instructions for the AI, e.g. 'Mention their newest product. Casual tone. Never mention funding.'" />
        {job && <div className="mt-3"><JobBar job={job} label="Regenerating" /></div>}
      </Card>
      {msg && <Alert kind={msg.kind}>{msg.text}</Alert>}
      {items.length ? (
        <Card title={`Sample ${idx + 1} of ${items.length} — read every one before approving`} actions={<>
          <Button size="sm" variant="secondary" disabled={idx === 0} onClick={() => setIdx(idx - 1)}>← Prev</Button>
          <Button size="sm" variant="secondary" disabled={idx >= items.length - 1} onClick={() => setIdx(idx + 1)}>Next →</Button>
          <Button size="sm" variant="ghost" onClick={resample}>New random sample</Button>
        </>}>
          <ReviewItem key={item.lead.id} item={item} onSave={saveLine} />
        </Card>
      ) : <Empty>Add leads to the campaign to review sample emails.</Empty>}
      {items.length > 0 && ["draft", "review", "paused"].includes(c.status) && (
        <div className="flex justify-end"><Button onClick={approve}>I reviewed the sample — approve campaign</Button></div>
      )}
    </div>
  );
}

function ReviewItem({ item, onSave }: { item: any; onSave: (id: number, line: string) => void }) {
  const l = item.lead;
  const [line, setLine] = useState(l.personal_line);
  useEffect(() => setLine(l.personal_line), [l.personal_line]);
  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <div className="space-y-3 text-sm">
        <div><b>{l.first_name} {l.last_name}</b> · {l.title} at {l.company} · <a href={l.website} target="_blank" rel="noreferrer" className="text-brand-600 underline">{l.domain}</a></div>
        <div className="flex flex-wrap gap-2">
          {l.icp_score != null && <Badge color="purple">{`ICP ${l.icp_score}`}</Badge>}
          {l.quality_flags.map((f: string) => <Badge key={f} color="yellow">{f}</Badge>)}
          {item.missing_variables.map((v: string) => <Badge key={v} color="red">{`empty {{${v}}}`}</Badge>)}
          {item.spam.warnings.map((w: string) => <Badge key={w} color="yellow">{w}</Badge>)}
        </div>
        <Field label="Personal line (edit if needed)"><Textarea rows={3} value={line} onChange={(e) => setLine(e.target.value)} /></Field>
        {line !== l.personal_line && <Button size="sm" onClick={() => onSave(l.id, line)}>Save line</Button>}
        <details className="rounded border bg-gray-50 p-2 text-xs" open><summary className="cursor-pointer text-gray-600">What the AI read on their website</summary><pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap">{l.research_text || "—"}</pre></details>
      </div>
      <div className="space-y-3">
        {item.emails.map((e: any) => (
          <div key={e.step_number} className="rounded border bg-white p-3 text-sm">
            <div className="mb-1 text-xs text-gray-500">Step {e.step_number} · day {e.day_offset}{e.step_type !== "email" && ` · ${e.step_type}`}</div>
            {e.subject && <div className="mb-2 font-medium">{e.subject}</div>}
            <pre className="whitespace-pre-wrap font-sans text-gray-800">{e.body}</pre>
          </div>
        ))}
      </div>
    </div>
  );
}

function SettingsTab({ c, onSaved }: { c: any; onSaved: (c: any) => void }) {
  const { data: inboxes } = useApi<any[]>("/api/inboxes");
  const [s, setS] = useState({ ...c });
  const [msg, setMsg] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  async function save() {
    try {
      const { name, provider, daily_cap_per_inbox, send_window_start, send_window_end, timezone, send_days, stop_on_company_reply, track_opens, track_clicks, inbox_ids } = s;
      onSaved(await api(`/api/campaigns/${c.id}`, { method: "PATCH", json: { name, provider, daily_cap_per_inbox, send_window_start, send_window_end, timezone, send_days, stop_on_company_reply, track_opens, track_clicks, inbox_ids } }));
      setMsg({ kind: "success", text: "Saved" });
    } catch (e: any) { setMsg({ kind: "error", text: e.message }); }
  }
  const toggle = (arr: number[], v: number) => (arr.includes(v) ? arr.filter((x) => x !== v) : [...arr, v].sort());
  return (
    <Card title="Campaign settings">
      <div className="grid gap-4 md:grid-cols-2">
        <Field label="Name"><Input value={s.name} onChange={(e) => setS({ ...s, name: e.target.value })} /></Field>
        <Field label="Send with">
          <Select value={s.provider} disabled={!!c.external_id} onChange={(e) => setS({ ...s, provider: e.target.value })}>
            <option value="native">Built-in sender (SMTP inboxes)</option><option value="instantly">Instantly</option><option value="smartlead">Smartlead</option>
          </Select>
        </Field>
        <Field label="Daily cap per inbox" hint="Stay at 30 or below to protect your domains."><Input type="number" min={1} max={50} value={s.daily_cap_per_inbox} onChange={(e) => setS({ ...s, daily_cap_per_inbox: Number(e.target.value) })} /></Field>
        <Field label="Timezone (of your prospects)"><Input value={s.timezone} onChange={(e) => setS({ ...s, timezone: e.target.value })} placeholder="America/New_York" /></Field>
        <Field label="Send window start (hour)"><Input type="number" min={0} max={23} value={s.send_window_start} onChange={(e) => setS({ ...s, send_window_start: Number(e.target.value) })} /></Field>
        <Field label="Send window end (hour)"><Input type="number" min={1} max={24} value={s.send_window_end} onChange={(e) => setS({ ...s, send_window_end: Number(e.target.value) })} /></Field>
        <Field label="Sending days">
          <div className="flex gap-1">{days.map((d, i) => <button key={d} type="button" onClick={() => setS({ ...s, send_days: toggle(s.send_days, i) })} className={cx("rounded border px-2 py-1 text-xs", s.send_days.includes(i) ? "border-brand-600 bg-brand-50 text-brand-700" : "text-gray-500")}>{d}</button>)}</div>
        </Field>
        <Field label="Sending inboxes (rotation pool)" hint={s.provider === "native" ? "Emails rotate across these, each lead sticks to one inbox." : "Optional: sending accounts already connected in Instantly/Smartlead."}>
          <div className="space-y-1">
            {inboxes?.length ? inboxes.map((i) => (
              <label key={i.id} className="flex items-center gap-2 text-sm"><input type="checkbox" checked={s.inbox_ids.includes(i.id)} onChange={() => setS({ ...s, inbox_ids: toggle(s.inbox_ids, i.id) })} />{i.email} <span className="text-xs text-gray-400">({i.sent_today}/{i.effective_cap} today)</span></label>
            )) : <span className="text-xs text-gray-500">No inboxes yet — add them under Deliverability.</span>}
          </div>
        </Field>
      </div>
      <div className="mt-4 space-y-2 text-sm">
        <label className="flex items-center gap-2"><input type="checkbox" checked={s.stop_on_company_reply} onChange={(e) => setS({ ...s, stop_on_company_reply: e.target.checked })} /> When anyone at a company replies, stop emailing their colleagues too</label>
        <label className="flex items-center gap-2"><input type="checkbox" checked={s.track_clicks} onChange={(e) => setS({ ...s, track_clicks: e.target.checked })} /> Track link clicks (incl. booking link)</label>
        <label className="flex items-center gap-2"><input type="checkbox" checked={s.track_opens} onChange={(e) => setS({ ...s, track_opens: e.target.checked })} /> Track opens (Instantly/Smartlead only — hurts deliverability, off is recommended)</label>
      </div>
      {msg && <div className="mt-3"><Alert kind={msg.kind}>{msg.text}</Alert></div>}
      <div className="mt-4 flex justify-end"><Button onClick={save}>Save settings</Button></div>
    </Card>
  );
}

function AnalyticsTab({ id }: { id: string }) {
  const { data } = useApi(`/api/campaigns/${id}/analytics`);
  if (!data) return <div className="text-sm text-gray-500">Loading…</div>;
  const s = data.stats;
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 lg:grid-cols-7">
        <Stat label="Sent" value={s.sent} sub={`${s.contacted} people`} />
        <Stat label="Opened" value={s.opened} sub={`${s.open_rate}%`} />
        <Stat label="Clicked" value={s.clicked} />
        <Stat label="Replied" value={s.replied} sub={`${s.reply_rate}%`} />
        <Stat label="Interested" value={s.interested} sub={`${s.interested_rate}%`} />
        <Stat label="Meetings" value={s.meetings} />
        <Stat label="Bounced" value={s.bounced} sub={`${s.bounce_rate}%`} />
      </div>
      <Card title="Daily activity"><BarChart data={data.daily} keys={[{ key: "sent", color: "#93b4fb", label: "Sent" }, { key: "replied", color: "#2955e0", label: "Replied" }, { key: "interested", color: "#16a34a", label: "Interested" }]} /></Card>
      <div className="grid gap-5 md:grid-cols-2">
        <Card title="By step">
          {data.steps.length ? <table className="tbl"><thead><tr><th>Step</th><th>Emails sent</th></tr></thead><tbody>{data.steps.map((r: any) => <tr key={r.step}><td>Step {r.step}</td><td className="tabular-nums">{r.sent}</td></tr>)}</tbody></table> : <Empty>Nothing sent yet.</Empty>}
        </Card>
        <Card title="A/B subject test">
          {data.ab.length > 1 ? (
            <table className="tbl"><thead><tr><th>Variant</th><th>Leads</th><th>Contacted</th><th>Replied</th><th>Reply rate</th></tr></thead>
              <tbody>{data.ab.map((r: any) => <tr key={r.variant}><td>{r.variant} {r.winner && <Badge color="green">winner</Badge>}</td><td>{r.leads}</td><td>{r.contacted}</td><td>{r.replied}</td><td>{r.reply_rate}%</td></tr>)}</tbody>
            </table>
          ) : <Empty>Add a “Subject B” to step 1 to run a test. A winner is shown after 100+ contacts per variant.</Empty>}
        </Card>
      </div>
      {s.leads_by_status && <Card title="Leads by status"><div className="flex flex-wrap gap-3 text-sm">{Object.entries(s.leads_by_status).map(([k, v]) => <span key={k}><Badge>{k}</Badge> {String(v)}</span>)}</div></Card>}
    </div>
  );
}


function AutopilotTab({ id }: { id: string }) {
  const { data, setData } = useApi<any>(`/api/campaigns/${id}/autopilot`);
  const [cfg, setCfg] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  useEffect(() => { if (data) setCfg(data.config); }, [data]);
  if (!data || !cfg) return <div className="text-sm text-gray-500">Loading…</div>;

  async function save(patch: Record<string, unknown> = {}) {
    const r = await api(`/api/campaigns/${id}/autopilot`, { method: "PUT", json: { ...cfg, ...patch } });
    setData(r); setCfg(r.config); setNote("Saved");
  }
  async function runNow() {
    setBusy(true); setNote("");
    try {
      const r = await api(`/api/campaigns/${id}/autopilot/run`, { method: "POST" });
      setData(r);
      const res = r.result || {};
      setNote(res.ran ? `Ran: ${res.added ?? 0} enrolled, ${res.personalize_queued ?? 0} queued for research, ${res.auto_replies ?? 0} replies answered` : "Not run — see the checklist above");
    } finally { setBusy(false); }
  }
  const set = (k: string, v: unknown) => setCfg({ ...cfg, [k]: v });
  const st = data.state || {};
  const Toggle = ({ k, label, hint }: { k: string; label: string; hint: string }) => (
    <label className="flex items-start gap-3 rounded-md border p-3 text-sm">
      <input type="checkbox" className="mt-1" checked={!!cfg[k]} onChange={(e) => set(k, e.target.checked)} />
      <span><span className="font-medium text-gray-900">{label}</span><span className="block text-xs text-gray-500">{hint}</span></span>
    </label>
  );

  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <div className="space-y-5 lg:col-span-2">
        <Card title="Autopilot" actions={
          <button onClick={() => save({ enabled: !cfg.enabled })}
            className={cx("relative inline-flex h-6 w-11 items-center rounded-full transition", cfg.enabled ? "bg-green-500" : "bg-gray-300")} aria-label="Turn autopilot on or off">
            <span className={cx("inline-block h-5 w-5 transform rounded-full bg-white shadow transition", cfg.enabled ? "translate-x-5" : "translate-x-0.5")} />
          </button>
        }>
          <p className="text-sm text-gray-600">
            {cfg.enabled ? "On — every 5 minutes it verifies new leads, researches them, writes openers, enrols the good ones and keeps sending."
              : "Off. Turn it on and this campaign runs itself: new leads in → verified → researched → personal opener → enrolled → sequence sent → hot replies answered."}
          </p>
          {data.blockers?.length > 0 && (
            <div className="mt-3"><Alert kind="warn"><div className="font-medium">Autopilot is waiting for:</div><ul className="ml-4 list-disc">{data.blockers.map((b: string) => <li key={b}>{b}</li>)}</ul></Alert></div>
          )}
          <p className="mt-3 text-xs text-gray-500">Safety stays on: a human must approve the campaign first, openers with quality flags wait for review, and every send still checks the do-not-contact list, the 2-per-company limit and the bounce guard.</p>
        </Card>

        <Card title="What it does">
          <div className="grid gap-3 md:grid-cols-2">
            <Toggle k="verify" label="1. Verify new leads" hint="Checks every new address (syntax, MX, disposable, ZeroBounce/NeverBounce)." />
            <Toggle k="personalize" label="2. Research + write openers" hint="Reads each website, finds buying signals and writes the first line with AI." />
            <Toggle k="auto_add" label="3. Enrol and start sending" hint="Leads that pass the gates below join this campaign and start the sequence." />
            <Toggle k="auto_reply" label="4. Answer interested replies" hint="Sends the AI reply with your booking link in the same thread, after a delay so you can step in first. Built-in sender only." />
            <Toggle k="digest" label="5. Daily report to Slack" hint="Yesterday's sends and replies, plus what autopilot did." />
          </div>
        </Card>

        <Card title="Gates">
          <div className="grid gap-3 md:grid-cols-3">
            <Field label="Minimum ICP score" hint="0–100, from the AI fit check."><Input type="number" value={cfg.min_icp} onChange={(e) => set("min_icp", e.target.value)} /></Field>
            <Field label="New leads per day" hint="Keeps volume safe for your inboxes."><Input type="number" value={cfg.max_new_per_day} onChange={(e) => set("max_new_per_day", e.target.value)} /></Field>
            <Field label="Reply delay (minutes)" hint="Time you get to answer yourself first."><Input type="number" value={cfg.reply_delay_minutes} onChange={(e) => set("reply_delay_minutes", e.target.value)} /></Field>
            <Field label="Min reply confidence" hint="0.5–1. Only clear “yes” replies get an automatic answer."><Input type="number" step="0.05" value={cfg.min_confidence} onChange={(e) => set("min_confidence", e.target.value)} /></Field>
            <label className="flex items-center gap-2 text-sm md:col-span-2"><input type="checkbox" checked={cfg.require_signal} onChange={(e) => set("require_signal", e.target.checked)} /> ⚡ Only enrol leads with a buying signal (hiring, funding, launch…)</label>
          </div>
          <div className="mt-4 flex items-center justify-end gap-2">
            {note && <span className="text-xs text-gray-500">{note}</span>}
            <Button variant="secondary" onClick={runNow} disabled={busy}>{busy ? "Running…" : "Run now"}</Button>
            <Button onClick={() => save()}>Save</Button>
          </div>
        </Card>
      </div>

      <div className="space-y-5">
        <div className="grid grid-cols-2 gap-3">
          <Stat label="Enrolled today" value={st.added_today ?? 0} sub={`limit ${cfg.max_new_per_day}`} />
          <Stat label="Enrolled total" value={st.added_total ?? 0} />
          <Stat label="Hot leads answered" value={st.auto_replies_total ?? 0} />
          <Stat label="Last run" value={<span className="text-sm">{st.last_run ? fmtDate(st.last_run) : "never"}</span>} />
        </div>
        <Card title="Activity">
          {st.log?.length ? (
            <ul className="max-h-[460px] space-y-2 overflow-auto text-xs">
              {st.log.map((e: any, i: number) => (
                <li key={i} className="border-l-2 border-brand-200 pl-2"><div className="text-gray-400">{fmtDate(e.at)}</div><div className="text-gray-700">{e.text}</div></li>
              ))}
            </ul>
          ) : <div className="text-xs text-gray-500">Nothing yet. Turn autopilot on, or press “Run now”.</div>}
        </Card>
      </div>
    </div>
  );
}
