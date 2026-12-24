"use client";
import { useQueryClient } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect, useState } from "react";
import { api, Company, supabase } from "@/lib/api";
import type { EngineState } from "./engine-state";
import { Aegis } from "./Aegis";
import { Assets, Findings, ReportView } from "./Scan";
import { label, Rows, Ticket, TicketList, useCompany, useDetail } from "./Tickets";
import { Engine, Err, Icon, Modal, Panel } from "./ui";

const Engine3D = dynamic(() => import("./Engine3D"), { ssr: false, loading: () => <div className="engine3d" /> });
type P = { company: Company; name: string };
type Stats = { active: number; critical: number; sla_breaches: number; total: number; awaiting_approval: number; avg_resolution_hours: number | null; verified: number; blocked: number; diverged: number; compensated: number; escalated: number; by_status: { status: string; n: number }[]; workload: { name: string; n: number }[] };

const Stat = ({ href, label: l, value }: { href: string; label: string; value: React.ReactNode }) => <Link className="stat" href={href}><span>{l}</span><b>{value}</b></Link>;

function Overview({ company, name }: P) {
  const stats = useCompany<Stats>(company, "/analytics");
  const recent = useCompany<{ items: Ticket[] }>(company, "/tickets?sort=newest");
  const { open, detail } = useDetail(company);
  const s = stats.data, base = `/w/${company.id}`, staff = company.permissions.includes("ai.execute");
  return (
    <>
      <div className="banner">
        <div>
          <div className="eyebrow"><Icon name="pulse" /> Service desk</div>
          <h1>Hello, {name.split(/\s|@/)[0]}.</h1>
          <p>{s ? `${s.active} active ticket${s.active === 1 ? "" : "s"} · ${s.awaiting_approval} awaiting approval` : "Loading…"}</p>
          <Link className="soft" href={`${base}/${staff ? "ai" : "my"}`}><Icon name={staff ? "stars" : "ticket"} />{staff ? "Open AI console" : "View tickets"}</Link>
        </div>
        <Engine />
      </div>
      <Err error={stats.error} />
      <div className="stats">
        <Stat href={`${base}/all`} label="Active tickets" value={s?.active ?? "…"} />
        <Stat href={`${base}/all`} label="Critical" value={s?.critical ?? "…"} />
        <Stat href={`${base}/approvals`} label="Approvals" value={s?.awaiting_approval ?? "…"} />
      </div>
      <Panel title="Recent tickets" action={<Link className="link" href={`${base}/all`}>View all</Link>}><Rows items={(recent.data?.items ?? []).slice(0, 5)} open={open} /></Panel>
      {detail}
    </>
  );
}

function AiConsole({ company }: P) {
  const client = useQueryClient();
  const [request, setRequest] = useState("");
  const [state, setState] = useState<EngineState>("idle");
  const [result, setResult] = useState<{ status: string; stop: string | null; message: string; trace: { tool: string; outcome: string; error?: { message?: string } }[] } | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [flat, setFlat] = useState(true);
  const history = useCompany<{ id: string; request: string; status: string; outcome: string | null; tools: string | null; duration_ms: number; created_at: string }[]>(company, "/executions");
  useEffect(() => setFlat(matchMedia("(prefers-reduced-motion: reduce)").matches || (navigator.hardwareConcurrency ?? 8) < 4), []);
  const run = async () => {
    setState("working"); setResult(null); setError(null);
    try {
      const r = await api(`/companies/${company.id}/agent`, "POST", { request });
      setResult(r);
      // the engine shows what actually happened, never a scripted animation
      setState(r.stop === "APPROVAL_REQUIRED" ? "approval" : r.stop === "ESCALATED" ? "escalated" : r.stop === "DIVERGENCE" ? "compensated" : r.status === "done" ? "verified" : "failed");
    } catch (e) { setError(e as Error); setState("failed"); }
    await client.invalidateQueries({ queryKey: ["company", company.id] });
  };
  return (
    <>
      <div className="hero">
        <div className="intro">
          <div className="eyebrow"><Icon name="pulse" />Verified execution pipeline</div>
          <h1>Execution Console</h1>
          <p>Ask for a helpdesk change. Every write is previewed, checked and recorded.</p>
          <div className="composer">
            <div className="field"><Icon name="stars" /><textarea aria-label="Helpdesk request" maxLength={1000} placeholder="Assign ticket T-0002 to E-002" value={request} onChange={(e) => setRequest(e.target.value)} /></div>
            <div className="bar"><span className="muted">{company.name}</span><button className="primary" disabled={state === "working" || !request.trim()} onClick={run}>{state === "working" ? "Verifying…" : "Run pipeline"}</button></div>
          </div>
        </div>
        {flat ? <Engine className={state === "working" ? "separate" : state === "failed" ? "redglow" : ["approval", "compensated", "escalated"].includes(state) ? "amberglow" : ""} /> : <Engine3D state={state} />}
      </div>
      <Err error={error} />
      {result && (
        <Panel title={`Result: ${result.stop ? label(result.stop.toLowerCase()) : result.status}`}>
          <p>{result.message}</p>
          {result.trace.map((s, i) => <div key={i} className={`step ${s.outcome === "ok" ? "" : "warn"}`}><Icon name="Verified" /><div><b>{s.tool}</b><small>{s.outcome}{s.error?.message && ` · ${s.error.message}`}</small></div></div>)}
        </Panel>
      )}
      <Panel title="Recent executions">
        {history.data?.length === 0 && <p className="empty">Nothing has run in this workspace yet.</p>}
        {history.data?.slice(0, 10).map((x) => <div key={x.id} className="step"><div><b>{x.request}</b><small>{x.status}{x.outcome && ` · ${x.outcome}`} · {x.duration_ms} ms · {new Date(x.created_at).toLocaleString()}</small></div></div>)}
      </Panel>
    </>
  );
}

type Approval = { id: string; method: string; args: Record<string, string>; diff: { key: string | number; changes: Record<string, unknown[]> }[]; risk: string; status: string; requester: string; expires_at: string };
function Approvals({ company }: P) {
  const client = useQueryClient();
  const q = useCompany<Approval[]>(company, "/approvals");
  const [message, setMessage] = useState("");
  const decide = async (id: string, approve: boolean) => {
    try { const r = await api(`/companies/${company.id}/approvals/${id}`, "POST", { approve }); setMessage(r.message ?? `Request ${r.status}.`); }
    catch (e) { setMessage((e as Error).message); }
    await client.invalidateQueries({ queryKey: ["company", company.id] });
  };
  return (
    <>
      <h1>Approvals</h1>
      <p>Scan findings and sensitive changes wait here.</p>
      {company.permissions.includes("analytics.read") && <Findings company={company} />}
      <p style={{ marginTop: 32 }}>Sensitive changes. Someone other than the requester must approve.</p>
      {message && <p role="status">{message}</p>}
      <Err error={q.error} />
      {q.data?.length === 0 && <p className="empty">No approval requests.</p>}
      {q.data?.map((a) => (
        <Panel key={a.id} title={label(a.method)} action={<span className={`pill ${a.status === "approved" ? "green" : a.status === "pending" ? "amber" : ""}`}>{a.status}</span>}>
          <p>Requested by {a.requester} · {a.risk} risk · expires {new Date(a.expires_at).toLocaleString()}</p>
          {a.diff.map((d, i) => Object.entries(d.changes).map(([field, [before, after]]) => <div key={`${i}-${field}`} className="step"><small>{d.key} · {field}: {String(before)} → {String(after)}</small></div>))}
          {a.status === "pending" && company.permissions.includes("approvals.decide") && <div className="buttons" style={{ marginBottom: 14 }}><button className="primary" onClick={() => decide(a.id, true)}>Approve</button><button className="soft" onClick={() => decide(a.id, false)}>Reject</button></div>}
        </Panel>
      ))}
    </>
  );
}

function Team({ company }: P) {
  const client = useQueryClient();
  const q = useCompany<{ members: { id: string; name: string; email: string; role: string; code: string | null }[]; departments: { id: string; name: string }[]; invitations: { id: string; email: string; role: string; accepted_at: string | null; revoked_at: string | null; expires_at: string }[] }>(company, "/team");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("engineer");
  const [link, setLink] = useState("");
  const [error, setError] = useState<Error | null>(null);
  const manage = company.permissions.includes("members.manage");
  const run = async (fn: () => Promise<unknown>) => { setError(null); try { await fn(); } catch (e) { setError(e as Error); } await client.invalidateQueries({ queryKey: ["company", company.id] }); };
  return (
    <>
      <h1>Team</h1>
      <Err error={q.error ?? error} />
      <Panel title="Members">{q.data?.members.map((m) => (
        <div key={m.id} className="row step"><b>{m.name}<small>{m.email}{m.code && ` · ${m.code}`}</small></b>
          {manage ? <select className="ctrl" aria-label={`Role of ${m.name}`} value={m.role} onChange={(e) => run(() => api(`/companies/${company.id}/members/${m.id}`, "PATCH", { role: e.target.value }))}>{["owner", "admin", "it_manager", "engineer", "employee", "auditor"].map((r) => <option key={r} value={r}>{label(r)}</option>)}</select> : <small>{label(m.role)}</small>}
        </div>))}</Panel>
      <Panel title="Departments">{q.data?.departments.map((d) => <div key={d.id} className="step">{d.name}</div>)}</Panel>
      {manage && (
        <Panel title="Invitations">
          <form className="filters" style={{ flexWrap: "wrap", marginBottom: 14 }} onSubmit={(e) => { e.preventDefault(); void run(async () => { const r = await api<{ token: string }>(`/companies/${company.id}/invitations`, "POST", { email, role }); setLink(`${location.origin}/invite/${r.token}`); setEmail(""); }); }}>
            <input className="ctrl" type="email" required placeholder="teammate@company.com" value={email} onChange={(e) => setEmail(e.target.value)} />
            <select className="ctrl" value={role} onChange={(e) => setRole(e.target.value)}>{["admin", "it_manager", "engineer", "employee", "auditor"].map((r) => <option key={r} value={r}>{label(r)}</option>)}</select>
            <button className="primary">Create link</button>
          </form>
          {link && <label>Copy this link now. It works once.<input className="ctrl" readOnly value={link} onFocus={(e) => e.target.select()} /></label>}
          {q.data?.invitations.map((i) => <div key={i.id} className="row step"><b>{i.email}<small>{label(i.role)} · {i.accepted_at ? "accepted" : i.revoked_at ? "revoked" : new Date(i.expires_at) < new Date() ? "expired" : "pending"}</small></b>{!i.accepted_at && !i.revoked_at && <button className="soft" onClick={() => run(() => api(`/companies/${company.id}/invitations/${i.id}`, "DELETE"))}>Revoke</button>}</div>)}
        </Panel>
      )}
    </>
  );
}

type Entry = Record<string, any>;
function Ledger({ company }: P) {
  const q = useCompany<{ ok: boolean; problems: string[]; entries: Entry[] }>(company, "/ledger");
  const [open, setOpen] = useState<Entry | null>(null);
  const [search, setSearch] = useState("");
  const rows = (q.data?.entries ?? []).filter((e) => JSON.stringify(e).toLowerCase().includes(search.toLowerCase())).reverse();
  return (
    <>
      <h1>Verification ledger</h1>
      {q.data && <p><span className={`pill ${q.data.ok ? "green" : "amber"}`}>{q.data.ok ? "Hash chain intact" : "Chain problem"}</span></p>}
      {q.data?.problems.map((p) => <p key={p} className="error">{p}</p>)}
      <Err error={q.error} />
      <input className="search" placeholder="Search tool, task or ticket" value={search} onChange={(e) => setSearch(e.target.value)} />
      <Panel title={`${rows.length} entries`}>{rows.map((e) => (
        <button key={e.seq} className="ticket" onClick={() => setOpen(e)}>
          <span>{label(e.kind)}{e.tool && ` · ${e.tool}`}<small>#{e.seq} · {e.task_id}</small></span>
          <span className="muted">{e.ts}</span><span className="muted">{e.latency_ms ? `${e.latency_ms} ms` : ""}</span>
          <span className={`pill ${e.oracle_verdict === "diverge" || e.kind === "divergence" ? "amber" : e.oracle_verdict === "agree" ? "green" : ""}`}>{e.oracle_verdict ?? e.kind}</span>
          <Icon name="next" />
        </button>))}</Panel>
      {open && <Modal title={`Entry #${open.seq}`} onClose={() => setOpen(null)}><pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", fontSize: 12 }}>{JSON.stringify(open, null, 2)}</pre></Modal>}
    </>
  );
}

function Contracts({ company }: P) {
  const q = useCompany<{ tool: string; mutates: boolean; requires: string[]; ensures: string[] }[]>(company, "/contracts");
  return (
    <>
      <h1>Tool contracts</h1>
      <p>The rules each helpdesk tool must satisfy, read from the running registry.</p>
      <Err error={q.error} />
      {q.data?.map((c) => <Panel key={c.tool} title={c.tool} action={<span className={`pill ${c.mutates ? "amber" : ""}`}>{c.mutates ? "writes" : "read only"}</span>}>
        <div className="step"><small>Before: {c.requires.map(label).join(", ") || "input validation"}</small></div>
        <div className="step"><small>After: {c.ensures.map(label).join(", ") || "none"}</small></div>
      </Panel>)}
    </>
  );
}

function Analytics({ company }: P) {
  const q = useCompany<Stats>(company, "/analytics");
  const s = q.data, base = `/w/${company.id}`;
  const tiles: [string, React.ReactNode][] = s ? [["Active tickets", s.active], ["Critical incidents", s.critical], ["SLA breaches", s.sla_breaches], ["Awaiting approval", s.awaiting_approval], ["Avg. resolution (h)", s.avg_resolution_hours === null ? "—" : s.avg_resolution_hours.toFixed(1)], ["Verified executions", s.verified], ["Blocked operations", s.blocked], ["Compensated", s.compensated], ["Escalated", s.escalated]] : [];
  const bars = (title: string, rows: { key: string; n: number }[]) => <Panel title={title}>{rows.map((r) => <div key={r.key} className="step" style={{ display: "block" }}>{label(r.key)} · {r.n}<br /><progress style={{ width: "100%" }} max={Math.max(...rows.map((x) => x.n), 1)} value={r.n} /></div>)}</Panel>;
  return (
    <>
      <h1>Analytics</h1>
      <p>Counted from this workspace’s records.</p>
      <Err error={q.error} />
      <div className="stats">{tiles.map(([l, v]) => <Stat key={l} href={`${base}/all`} label={l} value={v} />)}</div>
      {s && bars("Ticket status", s.by_status.map((x) => ({ key: x.status, n: x.n })))}
      {s && bars("Team workload", s.workload.map((x) => ({ key: x.name, n: x.n })))}
    </>
  );
}

function Settings({ company, name }: P) {
  const client = useQueryClient();
  const q = useCompany<{ approval_rules: string[]; ai_enabled: boolean }>(company, "/settings");
  const [error, setError] = useState<Error | null>(null);
  const [qr, setQr] = useState<{ id: string; qr: string } | null>(null);
  const [code, setCode] = useState("");
  const [message, setMessage] = useState("");
  const edit = company.permissions.includes("policies.manage");
  const save = async (next: { approval_rules: string[]; ai_enabled: boolean }) => {
    setError(null);
    try { await api(`/companies/${company.id}/settings`, "PUT", next); } catch (e) { setError(e as Error); }
    await client.invalidateQueries({ queryKey: ["company", company.id] });
  };
  const s = q.data;
  const toggle = (rule: string) => s && save({ ...s, approval_rules: s.approval_rules.includes(rule) ? s.approval_rules.filter((r) => r !== rule) : [...s.approval_rules, rule] });
  return (
    <>
      <h1>Settings</h1>
      <Err error={q.error ?? error} />
      <Panel title="Account"><p>{name} · {company.name}</p></Panel>
      {s && <Panel title="AI permissions and approvals">
        {!edit && <p>Only the owner can change these.</p>}
        <label className="row">Allow AI actions<input type="checkbox" disabled={!edit} checked={s.ai_enabled} onChange={() => save({ ...s, ai_enabled: !s.ai_enabled })} /></label>
        {[["close_critical", "Approve before closing critical tickets"], ["close_any", "Approve before closing any ticket"], ["book_oncall", "Approve on-call bookings"]].map(([k, l]) => <label key={k} className="row">{l}<input type="checkbox" disabled={!edit} checked={s.approval_rules.includes(k)} onChange={() => toggle(k)} /></label>)}
      </Panel>}
      <Panel title="Two-factor authentication">
        {!supabase ? <p>Needs Supabase sign-in, which is not configured on this deployment.</p> : qr ? (
          <form style={{ marginBottom: 14 }} onSubmit={async (e) => { e.preventDefault(); const r = await supabase!.auth.mfa.challengeAndVerify({ factorId: qr.id, code }); setMessage(r.error?.message ?? "Two-factor authentication is on."); if (!r.error) setQr(null); }}>
            <img src={qr.qr} alt="Scan with your authenticator app" width={180} />
            <label>Six-digit code<input className="ctrl" inputMode="numeric" value={code} onChange={(e) => setCode(e.target.value)} /></label>
            <button className="primary">Verify</button>
          </form>
        ) : <button className="soft" style={{ marginBottom: 14 }} onClick={async () => { const r = await supabase!.auth.mfa.enroll({ factorType: "totp" }); if (r.error) setMessage(r.error.message); else setQr({ id: r.data.id, qr: r.data.totp.qr_code }); }}>Set up authenticator app</button>}
        {message && <p>{message}</p>}
      </Panel>
    </>
  );
}

const VIEWS: Record<string, (p: P) => React.ReactNode> = {
  "": Overview, my: ({ company }) => <TicketList key="my" company={company} mine />, all: ({ company }) => <TicketList key="all" company={company} mine={false} />,
  ai: AiConsole, approvals: Approvals, aegis: Aegis, assets: Assets, report: ReportView, team: Team, ledger: Ledger, contracts: Contracts, analytics: Analytics, settings: Settings,
};

export function Views({ company, view, name }: P & { view: string }) {
  const View = VIEWS[view] ?? Overview;
  return <View key={company.id + view} company={company} name={name} />;
}
