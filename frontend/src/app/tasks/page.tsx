"use client";
import { useState } from "react";
import { Badge, Button, Card, Empty, PageHeader, Select } from "@/components/ui";
import { api, fmtDate } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function Tasks() {
  const [status, setStatus] = useState("open");
  const { data, reload } = useApi<any[]>(`/api/tasks?status=${status}`);
  async function set(id: number, s: string) {
    await api(`/api/tasks/${id}`, { method: "PATCH", json: { status: s } });
    reload();
  }
  const now = Date.now();
  return (
    <>
      <PageHeader title="Tasks" desc="Manual steps: LinkedIn connects/messages, calls, hot-lead replies, re-engagement and referrals."
        actions={<Select className="w-36" value={status} onChange={(e) => setStatus(e.target.value)}><option value="open">Open</option><option value="done">Done</option><option value="skipped">Skipped</option></Select>} />
      <Card>
        {data?.length ? (
          <table className="tbl">
            <thead><tr><th>Task</th><th>Type</th><th>Due</th><th>Notes</th><th></th></tr></thead>
            <tbody>
              {data.map((t) => {
                const due = new Date(t.due_at + "Z").getTime();
                return (
                  <tr key={t.id}>
                    <td className="font-medium">{t.title}<div className="text-xs font-normal text-gray-500">{t.email}{t.linkedin_url && <> · <a className="text-brand-600 underline" href={t.linkedin_url} target="_blank" rel="noreferrer">LinkedIn profile</a></>}</div></td>
                    <td><Badge color={t.task_type === "reply" ? "green" : "blue"}>{t.task_type}</Badge></td>
                    <td className={status === "open" && due < now ? "font-medium text-red-600" : "text-gray-500"}>{fmtDate(t.due_at)}</td>
                    <td className="max-w-sm whitespace-pre-wrap text-xs text-gray-600">{t.notes}</td>
                    <td className="whitespace-nowrap">{status === "open" && <><Button size="sm" onClick={() => set(t.id, "done")}>Done</Button> <Button size="sm" variant="ghost" onClick={() => set(t.id, "skipped")}>Skip</Button></>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : <Empty>Nothing to do. LinkedIn steps in your sequences show up here on their day.</Empty>}
      </Card>
    </>
  );
}
