"use client";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, Company } from "@/lib/api";
import { label, useCompany } from "./Tickets";
import { Err, Panel } from "./ui";

type Finding = { id: string; category: string; severity: string; title: string; detail: string; status: string; ticket_number: number | null; first_seen: string };
type Asset = { id: string; name: string; kind: string; url: string; owner: string; expires_on: string | null; reviewed_on: string | null };
type Report = {
  company: string; generated_at: string; generated_by: string; last_scan: { found: number; new: number; created_at: string } | null;
  stats: Record<string, any>; findings: Finding[]; assets: Asset[]; ledger: { ok: boolean; problems: string[] };
};
const KINDS = ["product", "server", "console", "network", "service", "licence", "process"];
const SEVERITIES = ["critical", "high", "medium", "low"];
const ticket = (n: number | null) => (n ? `T-${String(n).padStart(4, "0")}` : "");

function useAct(company: Company) {
  const client = useQueryClient();
  const [error, setError] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);
  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true); setError(null);
    try { await fn(); } catch (e) { setError(e as Error); }
    await client.invalidateQueries({ queryKey: ["company", company.id] });
    setBusy(false);
  };
  return { act, error, busy };
}

export function Findings({ company }: { company: Company }) {
  const q = useCompany<Finding[]>(company, "/findings");
  const { act, error, busy } = useAct(company);
  const decides = company.permissions.includes("approvals.decide");
  const decide = (id: string, approve: boolean) => act(() => api(`/companies/${company.id}/findings/${id}`, "POST", { approve }));
  const shown = q.data?.filter((f) => f.status !== "resolved") ?? [];
  return (
    <Panel title="Found by the system scan" action={decides && <button className="soft" disabled={busy} onClick={() => act(() => api(`/companies/${company.id}/scan`, "POST"))}>{busy ? "Working…" : "Scan now"}</button>}>
      <Err error={q.error ?? error} />
      {q.data && !shown.length && <p className="empty">Nothing to review.</p>}
      {shown.map((f) => (
        <div key={f.id} className="row step">
          <div><b>{f.title}</b><small>{f.severity} · {f.category} · {f.detail}</small></div>
          {f.status === "pending" && decides ? (
            <div className="tools"><button className="primary" disabled={busy} onClick={() => decide(f.id, true)}>Create ticket</button><button className="soft" disabled={busy} onClick={() => decide(f.id, false)}>Reject</button></div>
          ) : <span className="pill">{f.status === "approved" ? ticket(f.ticket_number) : f.status}</span>}
        </div>
      ))}
    </Panel>
  );
}

export function Assets({ company }: { company: Company }) {
  const q = useCompany<Asset[]>(company, "/assets");
  const { act, error, busy } = useAct(company);
  const manage = company.permissions.includes("assets.manage");
  return (
    <>
      <h1>Assets</h1>
      <p>The products, servers, consoles and services your scan keeps an eye on.</p>
      <Err error={q.error ?? error} />
      {manage && (
        <Panel title="Add an asset">
          <form onSubmit={(e) => {
            e.preventDefault();
            const form = e.currentTarget;
            const v = Object.fromEntries(new FormData(form)) as Record<string, string>;
            void act(async () => { await api(`/companies/${company.id}/assets`, "POST", { ...v, expires_on: v.expires_on || null, reviewed_on: v.reviewed_on || null }); form.reset(); });
          }}>
            <div className="fields">
              <label>Name<input className="ctrl" name="name" required maxLength={120} /></label>
              <label>Kind<select className="ctrl" name="kind">{KINDS.map((k) => <option key={k}>{k}</option>)}</select></label>
              <label>Web address (optional)<input className="ctrl" name="url" type="url" placeholder="https://" /></label>
              <label>Owner<input className="ctrl" name="owner" maxLength={120} /></label>
              <label>Expires on<input className="ctrl" name="expires_on" type="date" /></label>
              <label>Last reviewed<input className="ctrl" name="reviewed_on" type="date" /></label>
            </div>
            <button className="primary" disabled={busy} style={{ marginBottom: 14 }}>Add asset</button>
          </form>
        </Panel>
      )}
      <Panel title={`${q.data?.length ?? "…"} registered`}>
        {q.data?.map((a) => (
          <div key={a.id} className="row step">
            <div><b>{a.name}</b><small>{[a.kind, a.owner || "no owner", a.expires_on && `expires ${a.expires_on}`, a.url].filter(Boolean).join(" · ")}</small></div>
            {manage && <button className="soft" disabled={busy} onClick={() => act(() => api(`/companies/${company.id}/assets/${a.id}`, "DELETE"))}>Remove</button>}
          </div>
        ))}
      </Panel>
    </>
  );
}

const Table = ({ head, rows }: { head: string[]; rows: React.ReactNode[][] }) =>
  rows.length ? (
    <table><thead><tr>{head.map((h) => <th key={h}>{h}</th>)}</tr></thead><tbody>{rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>)}</tbody></table>
  ) : <p>None.</p>;

export function ReportView({ company }: { company: Company }) {
  const q = useCompany<Report>(company, "/report");
  const r = q.data;
  const open = r?.findings.filter((f) => f.status === "pending") ?? [];
  const s = r?.stats ?? {};
  return (
    <>
      <div className="row noprint"><h1>Report</h1><button className="primary" disabled={!r} onClick={() => print()}>Save as PDF</button></div>
      <Err error={q.error} />
      {r && (
        <article className="sheet">
          <header><h1>{r.company}</h1><p>IT operations and system health report · {new Date(r.generated_at).toLocaleString()} · prepared by {r.generated_by}</p></header>
          <h2>Summary</h2>
          <div className="figures">
            {[["Open findings", open.length], ["Critical or high", open.filter((f) => ["critical", "high"].includes(f.severity)).length], ["Active tickets", s.active], ["Past SLA", s.sla_breaches], ["Awaiting approval", s.awaiting_approval], ["Assets", r.assets.length]].map(([l, v]) => <div key={l}><b>{v}</b><span>{l}</span></div>)}
          </div>
          <p>Ledger integrity: <b>{r.ledger.ok ? "intact" : "problems found"}</b>. Last scan: {r.last_scan ? `${new Date(r.last_scan.created_at).toLocaleString()}, ${r.last_scan.found} finding(s)` : "never run"}.</p>
          <h2>Findings</h2>
          <Table head={["Severity", "Finding", "Detail", "State"]} rows={[...r.findings].sort((a, b) => SEVERITIES.indexOf(a.severity) - SEVERITIES.indexOf(b.severity)).map((f) => [f.severity, f.title, f.detail, ticket(f.ticket_number) || f.status])} />
          <h2>Assets</h2>
          <Table head={["Name", "Kind", "Owner", "Expires", "Reviewed", "Address"]} rows={r.assets.map((a) => [a.name, a.kind, a.owner || "—", a.expires_on ?? "—", a.reviewed_on ?? "never", a.url || "—"])} />
          <h2>Operations</h2>
          <Table head={["Ticket status", "Count"]} rows={(s.by_status ?? []).map((x: any) => [label(x.status), x.n])} />
          <Table head={["Team workload", "Active tickets"]} rows={(s.workload ?? []).map((x: any) => [x.name, x.n])} />
          <Table head={["AI and verified changes", "Count"]} rows={[["Verified", s.verified], ["Blocked", s.blocked], ["Compensated", s.compensated], ["Escalated", s.escalated]]} />
          <h2>What this report does not cover</h2>
          <p>It reads Twicewrit’s own records and the assets registered in it. Addresses get one web request each (reachability and certificate); private network addresses are skipped unless the server allows them. It does not discover devices, scan ports, test for vulnerabilities or read cloud consoles, so an empty findings list is not a security assessment.</p>
        </article>
      )}
    </>
  );
}
