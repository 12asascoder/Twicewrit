"use client";
import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, Company, signOut } from "@/lib/api";
import { useUi } from "@/lib/store";
import { useMe } from "@/lib/useMe";
import { NewTicket } from "./Tickets";
import { Views } from "./Views";
import { Icon, Logo, ThemeToggle } from "./ui";

/** [route, label, icon, permission needed to show it] */
export const PAGES: [string, string, string, string?][] = [
  ["", "Overview", "home"], ["my", "My tickets", "ticket"], ["all", "All tickets", "layers"],
  ["ai", "AI console", "stars", "ai.execute"], ["approvals", "Approvals", "Verified", "approvals.read"], ["team", "Team", "team"],
  ["ledger", "Verification ledger", "ledger", "ledger.read"], ["contracts", "Contracts", "layers"], ["analytics", "Analytics", "chart", "analytics.read"], ["assets", "Assets", "layers", "analytics.read"], ["report", "Report", "ledger", "analytics.read"], ["aegis", "AEGIS", "Verified", "aegis.read"], ["settings", "Settings", "settings"],
];
const allowed = (c: Company) => PAGES.filter(([, , , p]) => !p || c.permissions.includes(p));

function Palette({ company, companies }: { company: Company; companies: Company[] }) {
  const router = useRouter();
  const set = useUi((s) => s.set);
  const [q, setQ] = useState("");
  const commands = [
    ...allowed(company).map(([r, l]) => ({ label: `Go to ${l}`, run: () => router.push(`/w/${company.id}/${r}`) })),
    ...(company.permissions.includes("tickets.create") ? [{ label: "New ticket", run: () => set({ newTicket: true }) }] : []),
    ...companies.filter((c) => c.id !== company.id).map((c) => ({ label: `Switch to ${c.name}`, run: () => router.push(`/w/${c.id}`) })),
  ].filter((c) => c.label.toLowerCase().includes(q.toLowerCase()));
  const pick = (run: () => void) => { set({ palette: false }); run(); };
  return (
    <div className="palette" onClick={() => set({ palette: false })}>
      <div className="panel" role="dialog" aria-label="Command palette" onClick={(e) => e.stopPropagation()}>
        <input autoFocus className="search" style={{ marginTop: 0 }} placeholder="Type a command" value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === "Enter" && commands[0] && pick(commands[0].run)} />
        {commands.map((c) => <button key={c.label} className="item" style={{ display: "flex", width: "100%" }} onClick={() => pick(c.run)}>{c.label}</button>)}
      </div>
    </div>
  );
}

export function Shell({ companyId, view }: { companyId: string; view: string }) {
  const router = useRouter();
  const client = useQueryClient();
  const me = useMe();
  const { sidebar, palette, newTicket, set } = useUi();
  const company = me.data?.companies.find((c) => c.id === companyId);

  useEffect(() => {
    if (me.data && !company) router.replace("/workspaces");
  }, [me.data, company, router]);
  useEffect(() => {
    void api(`/companies/${companyId}/active`, "PUT").catch(() => {});
    // leaving a workspace drops everything cached for it
    return () => client.removeQueries({ queryKey: ["company", companyId] });
  }, [companyId, client]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); set({ palette: !useUi.getState().palette }); }
      if (e.key === "Escape") set({ palette: false, sidebar: false });
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [set]);
  useEffect(() => set({ sidebar: false }), [view, set]);

  if (!me.data || !company) return <p className="narrow">{me.error ? (me.error as Error).message : "Loading…"}</p>;
  const name = me.data.profile.full_name || me.data.profile.email;
  return (
    <div className={`shell ${sidebar ? "open" : ""}`}>
      <aside className="side">
        <Logo />
        <Link className="choice" href="/workspaces" onClick={(e) => { e.preventDefault(); router.push("/workspaces?choose=1"); }}>
          <span className="square">{company.name[0]}</span><span>{company.name}<small>Switch company</small></span><Icon name="down" />
        </Link>
        {allowed(company).map(([route, label, icon], i) => (
          <span key={label} style={{ display: "contents" }}>
            {["ai", "ledger"].includes(route) && i > 0 && <hr />}
            <Link className={`item ${view === route ? "on" : ""}`} href={`/w/${company.id}/${route}`}><Icon name={icon} />{label}</Link>
          </span>
        ))}
        <Link className="item" href="/account"><Icon name="settings" />Account security</Link>
        <button className="item user" style={{ display: "flex" }} onClick={async () => { await signOut(); client.clear(); router.push("/login"); }}>
          <span className="avatar">{name.split(/\s|@/).map((x) => x[0]).slice(0, 2).join("").toUpperCase()}</span>
          <span>{name}<small>{company.role.replace("_", " ")} · Sign out</small></span>
        </button>
      </aside>
      <section className="content" onClick={() => sidebar && set({ sidebar: false })}>
        <div className="row top">
          <button className="round menu" aria-label="Menu" onClick={(e) => { e.stopPropagation(); set({ sidebar: !sidebar }); }}><Icon name="menu" /></button>
          <span className="tag"><strong>{company.name}</strong> · {company.role.replace("_", " ")}{me.data.demo && " · Demo"}</span>
          <div className="tools">
            <ThemeToggle />
            <button className="soft" onClick={() => set({ palette: true })}>⌘K</button>
            {company.permissions.includes("tickets.create") && <button className="primary" onClick={() => set({ newTicket: true })}><Icon name="plus" />New ticket</button>}
          </div>
        </div>
        <Views company={company} view={view} name={name} />
      </section>
      {palette && <Palette company={company} companies={me.data.companies} />}
      {newTicket && <NewTicket company={company} onClose={() => set({ newTicket: false })} />}
    </div>
  );
}
