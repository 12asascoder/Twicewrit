"use client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Err, Logo, Panel, ThemeToggle } from "@/components/ui";
import { authCall, signOut, supabase } from "@/lib/api";
import { addPasskey } from "@/lib/passkey";

type Account = { email: string; mfa: boolean; recovery_codes_left: number; passkeys: { id: string; name: string; created_at: number }[] };

export default function Page() {
  const router = useRouter();
  const client = useQueryClient();
  const q = useQuery({ queryKey: ["account"], queryFn: () => authCall<Account>("/account"), retry: false, enabled: !supabase });
  const [error, setError] = useState<Error | null>(null);
  const [setup, setSetup] = useState<{ secret: string; uri: string } | null>(null);
  const [codes, setCodes] = useState<string[]>([]);
  const a = q.data;

  const act = (fn: (v: Record<string, string>) => Promise<unknown>) => async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    setError(null);
    try { await fn(Object.fromEntries(new FormData(form)) as Record<string, string>); form.reset(); } catch (x) { setError(x as Error); }
    await client.invalidateQueries({ queryKey: ["account"] });
  };
  const password = <label>Your password<input className="ctrl" name="password" type="password" autoComplete="current-password" required /></label>;
  const leave = async () => { await signOut(); client.clear(); router.push("/login"); };

  return (
    <div className="narrow">
      <div className="row"><Logo /><div className="tools"><ThemeToggle /><Link className="soft" href="/workspaces?choose=1">Back</Link></div></div>
      <h1>Account security</h1>
      {supabase && <p>Your sign-in is managed by Supabase, so these settings live there.</p>}
      <Err error={error ?? q.error} />
      {a && (
        <>
          <p>{a.email}. Everything here is stored only on this computer.</p>
          <Panel title="Authenticator codes" action={<span className="pill">{a.mfa ? "on" : "off"}</span>}>
            {codes.length > 0 && (
              <>
                <p><b>Save these recovery codes now.</b> Each works once if you lose your authenticator. They are not shown again.</p>
                <pre data-testid="recovery">{codes.join("\n")}</pre>
              </>
            )}
            {!a.mfa && !setup && <form onSubmit={act(async (v) => setSetup(await authCall("/mfa/start", v)))}>{password}<button className="primary">Set up</button></form>}
            {!a.mfa && setup && (
              <form onSubmit={act(async (v) => { setCodes((await authCall<{ recovery_codes: string[] }>("/mfa/enable", v)).recovery_codes); setSetup(null); })}>
                <p>Add this key to your authenticator app, or <a className="link" href={setup.uri}>open it in an app on this computer</a>.</p>
                <pre data-testid="secret" style={{ whiteSpace: "pre-wrap", wordBreak: "break-all" }}>{setup.secret}</pre>
                <label>Code from the app<input className="ctrl" name="code" inputMode="numeric" autoComplete="one-time-code" required minLength={6} /></label>
                <button className="primary">Turn on</button>
              </form>
            )}
            {a.mfa && (
              <form onSubmit={act(async (v) => { await authCall("/mfa/disable", { ...v, email: a.email }); setCodes([]); })}>
                <p>{a.recovery_codes_left} recovery codes left.</p>
                {password}
                <label>Current code or a recovery code<input className="ctrl" name="code" required /></label>
                <button className="soft">Turn off</button>
              </form>
            )}
          </Panel>
          <Panel title="Passkeys">
            {a.passkeys.map((k) => (
              <div key={k.id} className="row step">
                <span>{k.name}<small>added {new Date(k.created_at * 1000).toLocaleDateString()}</small></span>
                <form onSubmit={act(() => authCall(`/passkeys/${k.id}`, undefined, "DELETE"))}><button className="soft">Remove</button></form>
              </div>
            ))}
            <form onSubmit={act((v) => addPasskey(v.password, v.name))}>
              <label>Passkey name<input className="ctrl" name="name" maxLength={60} placeholder="This Mac" /></label>
              {password}
              <button className="primary">Add passkey</button>
            </form>
          </Panel>
          <Panel title="Sessions">
            <p>Sign out this and every other browser signed in to this account.</p>
            <form onSubmit={act(async () => { await authCall("/logout-all", {}); await leave(); })}><button className="soft">Sign out everywhere</button></form>
          </Panel>
        </>
      )}
      {q.error && <p><button className="soft" onClick={leave}>Sign in with your own account</button></p>}
    </div>
  );
}
