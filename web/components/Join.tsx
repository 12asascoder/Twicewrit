"use client";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api } from "@/lib/api";
import { useMe } from "@/lib/useMe";
import { Err, Welcome } from "./ui";

export function Join({ initial = "" }: { initial?: string }) {
  const router = useRouter();
  const client = useQueryClient();
  const me = useMe();
  const [value, setValue] = useState(initial);
  const [error, setError] = useState<Error | null>(null);
  return (
    <Welcome demo={me.data?.demo}>
      <section className="narrow">
        <h1>Join a company</h1>
        <p>Signed in as {me.data?.profile.email}. The invitation must be for this address.</p>
        <form onSubmit={async (e) => {
          e.preventDefault(); setError(null);
          try {
            const { company_id } = await api<{ company_id: string }>("/invitations/accept", "POST", { token: value.trim().split("/").pop() });
            await client.invalidateQueries({ queryKey: ["me"] });
            router.push(`/w/${company_id}`);
          } catch (err) { setError(err as Error); }
        }}>
          <label>Invitation link or code<input className="ctrl" required value={value} onChange={(e) => setValue(e.target.value)} /></label>
          <Err error={error} />
          <button className="primary">Join workspace</button>
        </form>
      </section>
    </Welcome>
  );
}
