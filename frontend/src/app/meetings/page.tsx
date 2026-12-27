"use client";
import { useState } from "react";
import { Alert, Badge, Button, Card, Empty, Field, Input, Modal, PageHeader, Select, Stat } from "@/components/ui";
import { api, fmtDate } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function Meetings() {
  const { data, reload } = useApi("/api/meetings");
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ invitee_email: "", scheduled_for: "", billable_amount: "" });
  const [err, setErr] = useState("");

  async function add() {
    setErr("");
    try {
      await api("/api/meetings", { method: "POST", json: { invitee_email: f.invitee_email, scheduled_for: f.scheduled_for || null, billable_amount: Number(f.billable_amount || 0) } });
      setOpen(false); reload();
    } catch (e: any) { setErr(e.message); }
  }
  async function setStatus(id: number, status: string) { await api(`/api/meetings/${id}`, { method: "PATCH", json: { status } }); reload(); }

  const items = data?.items ?? [];
  return (
    <>
      <PageHeader title="Meetings booked" desc="Your proof of results — and the basis for pay-per-meeting billing. Calendly / Cal.com bookings are added automatically via webhook."
        actions={<Button onClick={() => setOpen(true)}>Log a meeting</Button>} />
      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Booked" value={items.length} />
        <Stat label="Held" value={items.filter((m: any) => m.status === "held").length} />
        <Stat label="No-shows" value={items.filter((m: any) => m.status === "no_show").length} />
        <Stat label="Billable" value={`$${(data?.billable_total ?? 0).toLocaleString()}`} sub="booked + held" />
      </div>
      <Card>
        {items.length ? (
          <table className="tbl">
            <thead><tr><th>Invitee</th><th>When</th><th>Source</th><th>Amount</th><th>Status</th></tr></thead>
            <tbody>{items.map((m: any) => (
              <tr key={m.id}>
                <td>{m.invitee_email}</td><td>{fmtDate(m.scheduled_for)}</td><td>{m.source}</td><td className="tabular-nums">${m.billable_amount}</td>
                <td><Select className="w-32" value={m.status} onChange={(e) => setStatus(m.id, e.target.value)}>{["booked", "held", "no_show", "canceled"].map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}</Select></td>
              </tr>
            ))}</tbody>
          </table>
        ) : <Empty>No meetings yet. Connect your booking tool in Settings → Webhooks.</Empty>}
      </Card>
      <Modal open={open} onClose={() => setOpen(false)} title="Log a meeting">
        <div className="space-y-3">
          <Field label="Invitee email"><Input value={f.invitee_email} onChange={(e) => setF({ ...f, invitee_email: e.target.value })} /></Field>
          <Field label="Date & time"><Input type="datetime-local" value={f.scheduled_for} onChange={(e) => setF({ ...f, scheduled_for: e.target.value })} /></Field>
          <Field label="Billable amount ($)" hint="Leave empty to use the workspace default price per meeting."><Input type="number" value={f.billable_amount} onChange={(e) => setF({ ...f, billable_amount: e.target.value })} /></Field>
          {err && <Alert kind="error">{err}</Alert>}
          <div className="flex justify-end"><Button onClick={add} disabled={!f.invitee_email}>Save</Button></div>
        </div>
      </Modal>
    </>
  );
}
