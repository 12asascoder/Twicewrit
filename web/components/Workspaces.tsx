"use client";
import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { signOut } from "@/lib/api";
import { useMe } from "@/lib/useMe";
import { Err, Icon, Welcome } from "./ui";

export function Workspaces({ choose }: { choose: boolean }) {
  const router = useRouter();
  const client = useQueryClient();
  const me = useMe();
  useEffect(() => {
    const c = me.data?.companies;
    if (!c) return;
    sessionStorage.removeItem("tw-next");
    if (!c.length) return router.replace("/onboarding");
    if (choose) return;
    const last = c.find((x) => x.id === me.data!.profile.last_company_id);
    if (last) router.replace(`/w/${last.id}`);
    else if (c.length === 1) router.replace(`/w/${c[0].id}`);
  }, [me.data, choose, router]);
  return (
    <Welcome demo={me.data?.demo}>
      <section className="narrow">
        <div className="eyebrow">{me.data?.profile.full_name || me.data?.profile.email}</div>
        <h1>Choose a workspace</h1>
        <p>Each company has its own tickets and team.</p>
        <Err error={me.error} />
        {me.data?.companies.map((c) => (
          <Link key={c.id} className="choice" href={`/w/${c.id}`}>
            <span className="square">{c.name[0]}</span><span>{c.name}<small>{c.role.replace("_", " ")}</small></span><Icon name="next" />
          </Link>
        ))}
        <div className="buttons">
          <Link className="soft" href="/create-company"><Icon name="plus" />Create company</Link>
          <Link className="soft" href="/join-company">Join with invitation</Link>
        </div>
        <br />
        <button className="link" onClick={async () => { await signOut(); client.clear(); router.push("/login"); }}>Sign out</button>
      </section>
    </Welcome>
  );
}
