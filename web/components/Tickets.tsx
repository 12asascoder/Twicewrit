"use client";
import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { api, Company } from "@/lib/api";
import { Err, Icon, Modal, Panel } from "./ui";

export type Ticket = { number: number; code: string; title: string; description: string; priority: string; status: string; requester: string; assignee: string | null; assignee_code: string | null; lock_version: number; sla_due_at: string | null; sla_breached: boolean; comments?: { author: string; body: string; internal: boolean; created_at: string }[]; history?: { event: string; created_at: string }[] };
export const label = (s: string) => s.replaceAll("_", " ");
export const STATUSES = ["open", "triaged", "assigned", "in_progress", "waiting_for_user", "pending_approval", "resolved", "closed", "reopened"];
const pill = (s: string) => (["resolved", "closed"].includes(s) ? "green" : ["pending_approval", "waiting_for_user"].includes(s) ? "amber" : "");

export function useCompany<T>(company: Company, path: string) {
  return useQuery({ queryKey: ["company", company.id, path], queryFn: () => api<T>(`/companies/${company.id}${path}`) });
}

export function NewTicket({ company, onClose }: { company: Company; onClose: () => void }) {
  const client = useQueryClient();
  const [error, setError] = useState<Error | null>(null);
  const schema = z.object({ title: z.string().trim().min(1, "Add a subject.").max(200), description: z.string().trim().min(1, "Describe the problem.").max(4000), priority: z.enum(["low", "medium", "high", "critical"]) });
  const { register, handleSubmit, formState } = useForm<z.infer<typeof schema>>({ resolver: zodResolver(schema), defaultValues: { priority: "medium" } });
  return (
    <Modal title="New ticket" onClose={onClose}>
      <form noValidate onSubmit={handleSubmit(async (v) => {
        setError(null);
        try {
          const r = await api(`/companies/${company.id}/tickets`, "POST", v);
          if (!r.ok) throw new Error(r.error?.message ?? "The ticket was not created.");
          await client.invalidateQueries({ queryKey: ["company", company.id] });
          onClose();
        } catch (e) { setError(e as Error); }
      })}>
        <small>{company.name}</small>
        <label>Subject<input className="ctrl" {...register("title")} /></label>
        <label>Description<textarea className="ctrl" {...register("description")} /></label>
        <label>Priority<select className="ctrl" {...register("priority")}>{["low", "medium", "high", "critical"].map((p) => <option key={p}>{p}</option>)}</select></label>
        <p className="error">{formState.errors.title?.message ?? formState.errors.description?.message}</p>
        <Err error={error} />
        <button className="primary" disabled={formState.isSubmitting}>Create ticket</button>
      </form>
    </Modal>
  );
}

function Detail({ company, number, onClose }: { company: Company; number: number; onClose: () => void }) {
  const client = useQueryClient();
  const q = useCompany<Ticket>(company, `/tickets/${number}`);
  const team = useCompany<{ members: { code: string | null; name: string; available: boolean }[] }>(company, "/team");
  const [text, setText] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);
  const t = q.data;
  const can = (p: string) => company.permissions.includes(p);
  const act = async (action: string, value = "") => {
    setBusy(true); setError(null); setNotice("");
    try {
      const r = await api(`/companies/${company.id}/tickets/${number}/actions`, "POST", { action, value, version: t!.lock_version });
      if (r.status === "pending") setNotice("Sent for approval. Nothing changes until someone else approves it.");
      else if (!r.ok) throw new Error(r.error?.message ?? "The change was blocked.");
      else setText("");
    } catch (e) { setError(e as Error); }
    await client.invalidateQueries({ queryKey: ["company", company.id] });
    setBusy(false);
  };
  const btn = (l: string, a: string, v = "") => <button key={l} className="soft" disabled={busy} onClick={() => act(a, v)}>{l}</button>;
  return (
    <Modal title={t ? `${t.code} · ${label(t.status)}` : "Ticket"} onClose={onClose}>
      <Err error={q.error} />
      {t && (
        <>
          <p>{company.name} · {t.priority}{t.sla_due_at && ` · due ${new Date(t.sla_due_at).toLocaleString()}`}{t.sla_breached && <span className="red"> · SLA breached</span>}</p>
          <h2>{t.title}</h2>
          <p>{t.description}</p>
          <small>Requested by {t.requester} · Assigned to {t.assignee ?? "nobody"}</small>
          <div className="buttons">
            {t.status !== "closed" && can("tickets.update") && (<>
              {["open", "reopened"].includes(t.status) && btn("Triage", "triage")}
              {["open", "triaged", "reopened"].includes(t.status) && btn("Start", "status", "in_progress")}
              {["assigned", "in_progress", "waiting_for_user"].includes(t.status) && <>{btn("Resolve", "status", "resolved")}{btn("Wait for user", "wait")}</>}
              {btn("Close", "status", "closed")}
            </>)}
            {t.status === "resolved" && can("tickets.reopen") && btn("Reopen", "reopen")}
          </div>
          {can("tickets.assign") && t.status !== "closed" && (
            <label>Assign to<select className="ctrl" value={t.assignee_code ?? ""} disabled={busy} onChange={(e) => act("assign", e.target.value)}>
              <option value="" disabled>Choose an engineer</option>
              {team.data?.members.filter((m) => m.code && m.available).map((m) => <option key={m.code} value={m.code!}>{m.name}</option>)}
            </select></label>
          )}
          {can("comments.add") && t.status !== "closed" && (<>
            <label>Comment<textarea className="ctrl" value={text} maxLength={4000} onChange={(e) => setText(e.target.value)} /></label>
            <div className="buttons">
              <button className="primary" disabled={busy || !text.trim()} onClick={() => act("comment", text)}>Post comment</button>
              {can("comments.internal") && <button className="soft" disabled={busy || !text.trim()} onClick={() => act("note", text)}>Save internal note</button>}
            </div>
          </>)}
          {notice && <p>{notice}</p>}
          <Err error={error} />
          {t.comments?.map((c, i) => <div key={i} className="step"><b>{c.author}{c.internal && " · internal"}</b><small>{c.body}</small></div>)}
          <p>Activity</p>
          {t.history?.map((h, i) => <div key={i} className="step"><small>{new Date(h.created_at).toLocaleString()} · {h.event}</small></div>)}
        </>
      )}
    </Modal>
  );
}

export function Rows({ items, open }: { items: Ticket[]; open: (n: number) => void }) {
  if (!items.length) return <p className="empty">No tickets here.</p>;
  return <>{items.map((t) => (
    <button key={t.number} className="ticket" onClick={() => open(t.number)}>
      <span>{t.title}<small>{t.code} · {t.requester}</small></span>
      <span className="muted">{t.assignee ?? "Unassigned"}</span>
      <span className={t.priority === "critical" ? "red" : "muted"}>{t.priority}</span>
      <span className={`pill ${pill(t.status)}`}>{label(t.status)}</span>
      <Icon name="next" />
    </button>
  ))}</>;
}

export function useDetail(company: Company) {
  const [number, setNumber] = useState<number | null>(null);
  return { open: setNumber, detail: number !== null && <Detail company={company} number={number} onClose={() => setNumber(null)} /> };
}

export function TicketList({ company, mine }: { company: Company; mine: boolean }) {
  const [f, setF] = useState({ search: "", status: "", priority: "", sort: "newest", page: 1 });
  const [board, setBoard] = useState(false);
  const q = useCompany<{ items: Ticket[]; total: number; page_size: number }>(company, `/tickets?${new URLSearchParams({ ...f, page: String(f.page), mine: String(mine) })}`);
  const { open, detail } = useDetail(company);
  const set = (k: string, v: string) => setF({ ...f, [k]: v, page: 1 });
  const items = q.data?.items ?? [];
  const pages = Math.max(1, Math.ceil((q.data?.total ?? 0) / 25));
  const select = (k: "status" | "priority" | "sort", options: string[], all?: string) => (
    <select className="ctrl" aria-label={k} value={f[k]} onChange={(e) => set(k, e.target.value)}>
      {all && <option value="">{all}</option>}{options.map((o) => <option key={o} value={o}>{label(o)}</option>)}
    </select>
  );
  return (
    <>
      <h1>{mine ? "My tickets" : "All tickets"}</h1>
      <div className="filters" style={{ flexWrap: "wrap" }}>
        <input className="search" style={{ flex: 1, minWidth: 180 }} placeholder="Search by ticket ID or title" value={f.search} onChange={(e) => set("search", e.target.value)} />
        {select("status", ["active", ...STATUSES], "Any status")}{select("priority", ["critical", "high", "medium", "low"], "Any priority")}{select("sort", ["newest", "oldest", "priority", "sla"])}
        <button className="soft" onClick={() => setBoard(!board)}>{board ? "List" : "Board"}</button>
      </div>
      <Err error={q.error} />
      {board ? (
        <div className="kanban" style={{ marginTop: 20 }}>{STATUSES.filter((s) => items.some((t) => t.status === s)).map((s) => (
          <div key={s}><p>{label(s)}</p>{items.filter((t) => t.status === s).map((t) => <button key={t.number} className="choice" onClick={() => open(t.number)}>{t.title}<small>{t.code} · {t.priority}</small></button>)}</div>
        ))}</div>
      ) : <Panel title={`${q.data?.total ?? "…"} tickets`}><Rows items={items} open={open} /></Panel>}
      {pages > 1 && <div className="buttons"><button className="soft" disabled={f.page <= 1} onClick={() => setF({ ...f, page: f.page - 1 })}>Previous</button><span>Page {f.page} of {pages}</span><button className="soft" disabled={f.page >= pages} onClick={() => setF({ ...f, page: f.page + 1 })}>Next</button></div>}
      {detail}
    </>
  );
}
