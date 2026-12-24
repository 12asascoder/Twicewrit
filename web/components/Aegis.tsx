"use client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import { useState } from "react";
import { api, Company } from "@/lib/api";
import type { Node } from "./Topology3D";
import { Err, Panel } from "./ui";

const Topology3D = dynamic(() => import("./Topology3D"), { ssr: false });
type App = { id: string; name: string; environment: string; origin_url: string; online: boolean; last_seen_at: string | null; version: number; config: any; status: { instances?: { port: number; state: string }[]; epoch?: number; policy_version?: number; dropped?: number } };
type Overview = { totals: Record<string, number | null>; events: any[]; lifecycle: { ts: string; kind: string; app: string }[]; explain: Record<string, string> };
type Incident = { id: string; app: string; client: string; title: string; severity: string; status: string; events: number; assignee: string | null; blocked: boolean; simulated: boolean; note: string; last_seen: string };
type Baseline = { app: string; minutes_of_history: number; needed: number; simulated: boolean; unusual: { at: string; metric: string; why: string; score: number }[]; clients: { client: string; why: string }[] };
const TABS = ["Command center", "Traffic", "Anomalies", "Protection", "Incidents", "Audit"] as const;
const time = (t: string) => new Date(t).toLocaleTimeString();

export function Aegis({ company }: { company: Company }) {
  const [tab, setTab] = useState<(typeof TABS)[number]>("Command center");
  const client = useQueryClient();
  const base = `/companies/${company.id}/aegis`;
  const manage = company.permissions.includes("aegis.manage");
  // ponytail: polling every 3 s; switch to server-sent events if many dashboards watch at once
  const useAegis = <T,>(path: string) => useQuery({ queryKey: ["company", company.id, "aegis", path], queryFn: () => api<T>(base + path), refetchInterval: 3000 });
  const apps = useAegis<App[]>("/apps"), overview = useAegis<Overview>("/overview"), incidents = useAegis<Incident[]>("/incidents");
  const anomalies = useAegis<Baseline[]>("/anomalies");
  const audit = useAegis<{ created_at: string; who: string; action: string; detail: string }[]>("/audit");
  const [error, setError] = useState<Error | null>(null);
  const act = async (fn: () => Promise<unknown>) => {
    setError(null);
    try { await fn(); } catch (e) { setError(e as Error); }
    await client.invalidateQueries({ queryKey: ["company", company.id, "aegis"] });
  };
  const t = overview.data?.totals ?? {};
  const open = incidents.data?.filter((i) => i.status !== "resolved") ?? [];
  const simulated = Number(t.simulated ?? 0) > 0;

  return (
    <>
      <h1>AEGIS</h1>
      <p>Protection for your applications: gateway decisions, decoys and incidents.{simulated && <> <span className="pill">Includes simulated demo traffic</span></>}</p>
      <div className="tools" role="tablist" style={{ marginBottom: 18, flexWrap: "wrap" }}>
        {TABS.map((x) => <button key={x} role="tab" aria-selected={tab === x} className={tab === x ? "primary" : "soft"} onClick={() => setTab(x)}>{x}{x === "Incidents" && open.length ? ` (${open.length})` : ""}</button>)}
      </div>
      <Err error={error ?? apps.error ?? overview.error} />

      {tab === "Command center" && (
        <>
          <Panel title="Last 24 hours">
            <div className="figures">
              {[["Applications", apps.data?.length], ["Gateways online", apps.data?.filter((a) => a.online).length], ["Requests", t.requests], ["Reached the app", t.allowed], ["Denied", t.denied], ["Challenged", t.challenged], ["Sent to decoy", t.decoyed], ["Open incidents", open.length], ["App p95 (ms)", t.origin_p95_ms == null ? "—" : Math.round(t.origin_p95_ms)]].map(([l, v]) => <div key={l}><b>{v ?? "—"}</b><span>{l}</span></div>)}
            </div>
          </Panel>
          <TopologyPanel apps={apps.data ?? []} />
          <Panel title="Rotations and replacements">
            {!overview.data?.lifecycle.length && <p className="empty">None yet.</p>}
            {overview.data?.lifecycle.map((e, i) => <div key={i} className="row step"><span>{e.app} · {e.kind}</span><small>{time(e.ts)}</small></div>)}
          </Panel>
        </>
      )}

      {tab === "Traffic" && (
        <Panel title="Recent decisions">
          {!overview.data?.events.length && <p className="empty">No traffic yet. Point a gateway at your application, or run: make aegis-demo</p>}
          <div style={{ overflowX: "auto" }}>
            {!!overview.data?.events.length && (
              <table>
                <thead><tr>{["Time", "Application", "Client", "Request", "Risk", "Decision", "Status", "Why"].map((h) => <th key={h}>{h}</th>)}</tr></thead>
                <tbody>
                  {overview.data.events.map((e) => (
                    <tr key={e.decision} title={`Decision ${e.decision} · policy v${e.policy_version}`}>
                      <td>{time(e.ts)}</td><td>{e.app}{e.simulated && " · simulated"}</td><td>{e.client.slice(0, 8)}</td><td>{e.method} {e.route}</td><td>{e.score}</td>
                      <td>{e.action}{!e.enforced && e.action !== "ALLOW" && " (monitor only)"}</td><td>{e.status}</td><td>{e.reasons.map((r: string) => overview.data.explain[r] ?? r).join("; ") || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </Panel>
      )}

      {tab === "Anomalies" && (
        <>
          <p><small>Minutes and clients far above each application's own recent normal. For your attention only: nothing is blocked because of this page.</small></p>
          {!anomalies.data?.length && <p className="empty">No applications yet.</p>}
          {anomalies.data?.map((a) => (
            <Panel key={a.app} title={a.app} action={a.simulated && <span className="pill">includes synthetic data</span>}>
              {a.minutes_of_history < a.needed ? <p className="empty">Still learning: {a.minutes_of_history} of {a.needed} minutes of history.</p> : !a.unusual.length && !a.clients.length && <p className="empty">Nothing unusual in the last 24 hours.</p>}
              {a.unusual.map((u) => <div key={u.at + u.metric} className="row step"><span>{u.why}<small>{new Date(u.at).toLocaleString()}</small></span><span className="pill">{u.score}× spread</span></div>)}
              {a.clients.map((x) => <div key={x.client} className="row step"><span>Client {x.client.slice(0, 8)}<small>{x.why}</small></span></div>)}
            </Panel>
          ))}
        </>
      )}

      {tab === "Protection" && (
        <>
          {apps.data?.map((a) => <Protected key={a.id} app={a} base={base} manage={manage} act={act} />)}
          {manage && <Register base={base} act={act} />}
        </>
      )}

      {tab === "Incidents" && (
        <Panel title="Incidents">
          {!incidents.data?.length && <p className="empty">No incidents.</p>}
          {incidents.data?.map((i) => (
            <div key={i.id} className="row step">
              <div><b>{i.title}</b><small>{i.severity} · {i.app} · client {i.client.slice(0, 8)} · {i.events} event(s) · last {time(i.last_seen)}{i.assignee && ` · ${i.assignee}`}{i.blocked && " · blocked"}{i.simulated && " · simulated"}{i.note && ` · ${i.note}`}</small></div>
              <div className="tools">
                <span className="pill">{i.status}</span>
                {manage && i.status !== "resolved" && <>
                  {!i.assignee && <button className="soft" onClick={() => act(() => api(`${base}/incidents/${i.id}`, "POST", { action: "assign_to_me" }))}>Take</button>}
                  <button className="soft" onClick={() => act(() => api(`${base}/incidents/${i.id}`, "POST", { action: i.blocked ? "unblock" : "block" }))}>{i.blocked ? "Unblock" : "Block 1 hour"}</button>
                  <button className="primary" onClick={() => act(() => api(`${base}/incidents/${i.id}`, "POST", { action: "resolve" }))}>Resolve</button>
                </>}
              </div>
            </div>
          ))}
        </Panel>
      )}

      {tab === "Audit" && (
        <Panel title="Administrative actions">
          {audit.data?.map((a, i) => <div key={i} className="row step"><span><b>{a.action}</b> {a.detail}<small>{a.who}</small></span><small>{new Date(a.created_at).toLocaleString()}</small></div>)}
        </Panel>
      )}
    </>
  );
}

function TopologyPanel({ apps }: { apps: App[] }) {
  const nodes: Node[] = [], links: [string, string][] = [];
  // most recently seen first, so old demo registrations do not crowd the picture
  const shown = [...apps].sort((a, b) => String(b.last_seen_at).localeCompare(String(a.last_seen_at))).slice(0, 3);
  shown.forEach((a, i) => {
    const z = (i - (shown.length - 1) / 2) * 2.6;
    nodes.push({ id: a.id, label: `Gateway · ${a.online ? "online" : "offline"}`, state: a.online ? "online" : "offline", x: 0, y: 0, z });
    nodes.push({ id: `${a.id}o`, label: a.name, state: a.online ? "origin" : "offline", x: 3, y: 0, z });
    links.push([a.id, `${a.id}o`]);
    (a.online ? a.status.instances ?? [] : []).forEach((d, n) => {
      nodes.push({ id: `${a.id}d${n}`, label: `Decoy ${d.state.toLowerCase()}`, state: d.state, x: -3, y: (n - 1) * 1.4, z });
      links.push([a.id, `${a.id}d${n}`]);
    });
  });
  return (
    <Panel title="Topology">
      {!nodes.length ? <p className="empty">Register an application to see it here.</p> : (
        <>
          <Topology3D nodes={nodes} links={links} />
          {shown.map((a) => <div key={a.id} className="row step"><span>{a.name}</span><small>{a.online ? `online · rotation ${a.status.epoch ?? 0} · decoys: ${(a.status.instances ?? []).map((d) => d.state.toLowerCase()).join(", ")}` : "gateway offline"}</small></div>)}
        </>
      )}
    </Panel>
  );
}

type Act = (fn: () => Promise<unknown>) => Promise<void>;

function Protected({ app, base, manage, act }: { app: App; base: string; manage: boolean; act: Act }) {
  const [preview, setPreview] = useState<{ requests: number; changed: number; with_draft: Record<string, number> } | null>(null);
  const versions = useQuery({ queryKey: ["aegis-versions", app.id, app.version], queryFn: () => api<{ version: number; note: string }[]>(`${base}/apps/${app.id}/versions`) });
  const draft = (form: HTMLFormElement) => {
    const v = Object.fromEntries(new FormData(form)) as Record<string, string>;
    return {
      note: v.note,
      config: { ...app.config, mode: v.mode, rate_per_minute: Number(v.rate), rotation: { interval_seconds: Number(v.every), paused: v.paused === "on" },
        inspect_body: v.inspect_body === "on", max_body_kb: Number(v.max_body_kb), content_types: v.content_types.split(",").map((x) => x.trim()).filter(Boolean),
        bands: { monitor: Number(v.monitor), verify: Number(v.verify), isolate: Number(v.isolate), deny: Number(v.deny) } },
    };
  };
  const c = app.config;
  return (
    <Panel title={app.name} action={<span className="pill">{app.online ? "gateway online" : "gateway offline"} · policy v{app.version} · {c.mode}</span>}>
      <p>{app.environment} · {app.origin_url}{app.online && app.status.policy_version !== app.version && " · gateway has not picked up the latest policy yet"}</p>
      <form key={app.version} onSubmit={(e) => { e.preventDefault(); const body = draft(e.currentTarget); void act(() => api(`${base}/apps/${app.id}/policy`, "PUT", body)); }}>
        <fieldset disabled={!manage} style={{ border: 0, padding: 0, margin: 0 }}>
          <div className="fields">
            <label>Mode<select className="ctrl" name="mode" defaultValue={c.mode}><option value="monitor">Monitor only</option><option value="enforce">Enforce</option></select></label>
            <label>Requests per minute<input className="ctrl" name="rate" type="number" min={5} defaultValue={c.rate_per_minute} /></label>
            <label>Rotate decoys every<select className="ctrl" name="every" defaultValue={c.rotation.interval_seconds}>{[10, 30, 60, 300, 900, 3600].map((s) => <option key={s} value={s}>{s < 60 ? `${s} seconds` : `${s / 60} min`}</option>)}</select></label>
            {(["monitor", "verify", "isolate", "deny"] as const).map((b) => <label key={b}>Risk score to {b}<input className="ctrl" name={b} type="number" min={1} max={100} defaultValue={c.bands[b]} /></label>)}
            <label>Largest request body (KB)<input className="ctrl" name="max_body_kb" type="number" min={1} max={1000} defaultValue={c.max_body_kb ?? 1000} /></label>
            <label>Allowed body types (empty: any)<input className="ctrl" name="content_types" defaultValue={(c.content_types ?? []).join(", ")} placeholder="application/json" /></label>
            <label>Change note<input className="ctrl" name="note" maxLength={200} /></label>
          </div>
          <label style={{ display: "flex", gap: 8 }}><input type="checkbox" name="inspect_body" defaultChecked={c.inspect_body ?? true} />Look for attacks inside request bodies</label>
          <label style={{ display: "flex", gap: 8 }}><input type="checkbox" name="paused" defaultChecked={c.rotation.paused} />Pause rotation</label>
          <div className="tools">
            <button className="primary">Deploy</button>
            <button type="button" className="soft" onClick={(e) => { const body = draft(e.currentTarget.form!); void act(async () => setPreview(await api(`${base}/apps/${app.id}/simulate`, "POST", body))); }}>Preview on past traffic</button>
          </div>
        </fieldset>
      </form>
      {preview && <p><small>Preview covers risk bands, rules and exclusions, not changes to what the gateway detects.</small></p>}
      {preview && <p>Of {preview.requests} recorded requests, {preview.changed} would be decided differently: {Object.entries(preview.with_draft).map(([k, n]) => `${k} ${n}`).join(", ") || "none"}.</p>}
      <Rules config={c} manage={manage} save={(config, note) => act(() => api(`${base}/apps/${app.id}/policy`, "PUT", { config, note }))} />
      {manage && <button className="soft" onClick={() => confirm(`Remove ${app.name}? Its gateway key stops working and its events and incidents are deleted.`) && act(() => api(`${base}/apps/${app.id}`, "DELETE"))}>Remove application</button>}
      {versions.data?.slice(1, 6).map((v) => <div key={v.version} className="row step"><small>v{v.version} {v.note}</small>{manage && <button className="soft" onClick={() => act(() => api(`${base}/apps/${app.id}/rollback/${v.version}`, "POST"))}>Roll back</button>}</div>)}
    </Panel>
  );
}

type Rule = { name: string; path_prefix: string; method?: string; action: string; priority?: number };
type Exclusion = { signal: string; path_prefix: string; expires: string };
const SIGNALS = ["attack", "trap", "scanner", "guessing", "rate", "burst", "oversize", "content_type"];

function Rules({ config, manage, save }: { config: any; manage: boolean; save: (config: any, note: string) => Promise<void> }) {
  const rules: Rule[] = config.rules, exclusions: Exclusion[] = config.exclusions;
  const add = (key: "rules" | "exclusions", note: string) => async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v: Record<string, any> = Object.fromEntries(new FormData(e.currentTarget));
    if (v.priority) v.priority = Number(v.priority);
    await save({ ...config, [key]: [...config[key], v] }, note);
  };
  const remove = (key: "rules" | "exclusions", i: number, note: string) => save({ ...config, [key]: config[key].filter((_: unknown, n: number) => n !== i) }, note);
  return (
    <details>
      <summary>Rules ({rules.length}) and exclusions ({exclusions.length})</summary>
      <p><small>A rule can only make a decision stricter. An exclusion ignores one kind of detection under one path, until a date.</small></p>
      {rules.map((r, i) => <div key={i} className="row step"><span>{r.name}<small>{r.method || "*"} {r.path_prefix} → {r.action} · priority {r.priority ?? 100}</small></span>{manage && <button className="soft" onClick={() => remove("rules", i, `removed rule ${r.name}`)}>Remove</button>}</div>)}
      {exclusions.map((x, i) => <div key={i} className="row step"><span>Ignore {x.signal}<small>under {x.path_prefix} until {x.expires}</small></span>{manage && <button className="soft" onClick={() => remove("exclusions", i, "removed exclusion")}>Remove</button>}</div>)}
      {manage && (
        <>
          <form onSubmit={add("rules", "added rule")}>
            <div className="fields">
              <label>Rule name<input className="ctrl" name="name" required maxLength={80} /></label>
              <label>Path starts with<input className="ctrl" name="path_prefix" required pattern="/.*" placeholder="/admin" /></label>
              <label>Method<select className="ctrl" name="method">{["*", "GET", "POST", "PUT", "PATCH", "DELETE"].map((m) => <option key={m}>{m}</option>)}</select></label>
              <label>Action<select className="ctrl" name="action">{["DENY", "CHALLENGE", "RATE_LIMIT", "MONITOR"].map((a) => <option key={a}>{a}</option>)}</select></label>
              <label>Priority (lower first)<input className="ctrl" name="priority" type="number" defaultValue={100} /></label>
            </div>
            <button className="soft">Add rule</button>
          </form>
          <form onSubmit={add("exclusions", "added exclusion")}>
            <div className="fields">
              <label>Ignore detection<select className="ctrl" name="signal">{SIGNALS.map((x) => <option key={x}>{x}</option>)}</select></label>
              <label>Path starts with<input className="ctrl" name="path_prefix" required pattern="/.*" /></label>
              <label>Until<input className="ctrl" name="expires" type="date" required /></label>
            </div>
            <button className="soft">Add exclusion</button>
          </form>
        </>
      )}
    </details>
  );
}

function Register({ base, act }: { base: string; act: Act }) {
  const [key, setKey] = useState("");
  return (
    <Panel title="Protect an application">
      <form onSubmit={(e) => {
        e.preventDefault();
        const form = e.currentTarget;
        const body = Object.fromEntries(new FormData(form));
        void act(async () => { setKey((await api<{ gateway_key: string }>(`${base}/apps`, "POST", body)).gateway_key); form.reset(); });
      }}>
        <div className="fields">
          <label>Name<input className="ctrl" name="name" required maxLength={80} /></label>
          <label>Environment<select className="ctrl" name="environment"><option>development</option><option>staging</option><option>production</option></select></label>
          <label>Application address<input className="ctrl" name="origin_url" type="url" required placeholder="http://127.0.0.1:8600" /></label>
        </div>
        <button className="primary">Register</button>
      </form>
      {key && (
        <>
          <p>Gateway key, shown once. Start the gateway on the machine that can reach your application (monitor mode until you switch it):</p>
          <pre style={{ whiteSpace: "pre-wrap", wordBreak: "break-all" }}>AEGIS_KEY={key} python -m aegis.gateway --upstream YOUR_APP_ADDRESS</pre>
        </>
      )}
    </Panel>
  );
}
