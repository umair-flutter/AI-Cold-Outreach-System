"use client";
import { useState } from "react";
import { Alert, Badge, Button, Card, Empty, Input, PageHeader } from "@/components/ui";
import { api, fmtDate } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function DNC() {
  const [q, setQ] = useState("");
  const { data, reload } = useApi<any[]>(`/api/dnc?q=${encodeURIComponent(q)}`);
  const [value, setValue] = useState("");
  const [globalList, setGlobalList] = useState(false);
  const [msg, setMsg] = useState<{ kind: "success" | "error"; text: string } | null>(null);

  async function add() {
    setMsg(null);
    try { await api("/api/dnc", { method: "POST", json: { value, reason: "manual", global_list: globalList } }); setValue(""); reload(); }
    catch (e: any) { setMsg({ kind: "error", text: e.message }); }
  }
  async function upload(file: File) {
    const fd = new FormData(); fd.append("file", file);
    const r = await api("/api/dnc/import", { method: "POST", body: fd });
    setMsg({ kind: "success", text: `Added ${r.added} entries` }); reload();
  }
  async function remove(id: number) {
    setMsg(null);
    try { await api(`/api/dnc/${id}`, { method: "DELETE" }); reload(); } catch (e: any) { setMsg({ kind: "error", text: e.message }); }
  }

  return (
    <>
      <PageHeader title="Do-not-contact" desc="Checked at import, before every send, and when a campaign launches. Unsubscribes land here automatically and can't be removed." />
      <Card className="mb-4">
        <div className="flex flex-wrap items-center gap-2">
          <Input className="max-w-xs" value={value} onChange={(e) => setValue(e.target.value)} placeholder="email@company.com or company.com" />
          <label className="flex items-center gap-1 text-xs"><input type="checkbox" checked={globalList} onChange={(e) => setGlobalList(e.target.checked)} />All workspaces</label>
          <Button onClick={add} disabled={!value}>Add</Button>
          <label className="ml-auto cursor-pointer text-sm text-brand-600 hover:underline">Bulk upload CSV<input type="file" accept=".csv,.txt" className="hidden" onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} /></label>
        </div>
        <p className="mt-2 text-xs text-gray-500">Tip: add your existing customers’ domains and competitors so they’re never cold emailed.</p>
      </Card>
      {msg && <div className="mb-4"><Alert kind={msg.kind}>{msg.text}</Alert></div>}
      <Card title={`${data?.length ?? 0} entries`} actions={<Input className="w-56" placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} />}>
        {data?.length ? (
          <table className="tbl">
            <thead><tr><th>Value</th><th>Type</th><th>Reason</th><th>Added</th><th></th></tr></thead>
            <tbody>{data.map((d) => (
              <tr key={d.id}>
                <td className="font-mono text-xs">{d.value} {d.global && <Badge color="purple">global</Badge>}</td>
                <td>{d.kind}</td><td className="text-gray-600">{d.reason}</td><td className="text-gray-500">{fmtDate(d.created_at)}</td>
                <td>{!d.global && <Button size="sm" variant="ghost" onClick={() => remove(d.id)}>Remove</Button>}</td>
              </tr>
            ))}</tbody>
          </table>
        ) : <Empty>The list is empty.</Empty>}
      </Card>
    </>
  );
}
