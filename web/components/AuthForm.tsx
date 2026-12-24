"use client";
import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { API, localSignIn, oauthProviders, supabase } from "@/lib/api";
import { Engine, Err, Icon, Welcome } from "./ui";

type Mode = "login" | "signup" | "verify-email" | "forgot-password" | "reset-password";
const email = z.string().email("Enter a valid email.");
const password = z.string().min(10, "Use at least 10 characters.");
const schemas = {
  login: z.object({ email, password: z.string().min(1, "Enter your password.") }),
  signup: z.object({ email, password }),
  "forgot-password": z.object({ email }),
  "reset-password": z.object({ password }),
  "verify-email": z.object({ email }),
};
const titles = { login: "Sign in", signup: "Create account", "verify-email": "Verify your email", "forgot-password": "Reset password", "reset-password": "Choose a new password" };

export function AuthForm({ mode }: { mode: Mode }) {
  const router = useRouter();
  const [demo, setDemo] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const [notice, setNotice] = useState("");
  const [code, setCode] = useState<string | null>(null);
  const { register, handleSubmit, formState } = useForm<{ email: string; password: string }>({ resolver: zodResolver(schemas[mode]) as any });
  useEffect(() => { fetch(`${API}/health`).then((r) => r.json()).then((h) => setDemo(h.demo)).catch(() => setError(new Error("The API is not reachable."))); }, []);

  const done = () => router.push(sessionStorage.getItem("tw-next") ?? "/workspaces");
  const run = async (fn: () => Promise<unknown>) => { setError(null); try { await fn(); } catch (e) { setError(e as Error); } };
  const must = async <T extends { error: Error | null }>(p: Promise<T>) => { const r = await p; if (r.error) throw r.error; return r; };

  const local = !supabase && (mode === "login" || mode === "signup");
  const submit = handleSubmit((v) => run(async () => {
    if (!supabase) { await localSignIn(mode as "login" | "signup", v); done(); return; }
    const auth = supabase!.auth;
    if (mode === "signup") { await must(auth.signUp({ ...v, options: { emailRedirectTo: `${location.origin}/login` } })); router.push("/verify-email"); }
    else if (mode === "login") {
      await must(auth.signInWithPassword(v));
      const { data } = await auth.mfa.getAuthenticatorAssuranceLevel();
      if (data?.nextLevel === "aal2" && data.currentLevel !== "aal2") setCode(""); else done();
    } else if (mode === "forgot-password") { await must(auth.resetPasswordForEmail(v.email, { redirectTo: `${location.origin}/reset-password` })); setNotice("Check your email for the reset link."); }
    else if (mode === "reset-password") { await must(auth.updateUser({ password: v.password })); done(); }
    else { await must(auth.resend({ type: "signup", email: v.email })); setNotice("Verification email sent again."); }
  }));

  const verifyMfa = () => run(async () => {
    const factor = (await must(supabase!.auth.mfa.listFactors())).data!.totp[0];
    await must(supabase!.auth.mfa.challengeAndVerify({ factorId: factor.id, code: code! }));
    done();
  });

  return (
    <Welcome demo={demo}>
      <div className="introGrid">
        <section>
          <div className="eyebrow"><Icon name="pulse" /> Verified execution pipeline</div>
          <h1>Welcome to<br /><span className="blue">Twicewrit.</span></h1>
          <p>One place for your team’s IT requests, approvals and verified AI actions.</p>
          <div className="panel auth">
            <h2>{titles[mode]}</h2>
            {supabase && code !== null && (
              <form onSubmit={(e) => { e.preventDefault(); void verifyMfa(); }}>
                <label>Authenticator code<input className="ctrl" inputMode="numeric" value={code} onChange={(e) => setCode(e.target.value)} /></label>
                <button className="primary">Verify</button>
              </form>
            )}
            {(supabase || local) && code === null && (
              <form onSubmit={submit} noValidate>
                {mode !== "reset-password" && <label>Email<input className="ctrl" type="email" autoComplete="email" {...register("email")} /></label>}
                {["login", "signup", "reset-password"].includes(mode) && <label>Password<input className="ctrl" type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} {...register("password")} /></label>}
                <p className="error">{formState.errors.email?.message ?? formState.errors.password?.message}</p>
                <button className="primary" disabled={formState.isSubmitting}>{titles[mode]}</button>
              </form>
            )}
            {supabase && mode === "login" && oauthProviders.map((p) => (
              <button key={p} className="soft" onClick={() => supabase!.auth.signInWithOAuth({ provider: p, options: { redirectTo: `${location.origin}/workspaces` } })}>
                Continue with {p === "azure" ? "Microsoft" : p === "apple" ? "Apple" : "Google"}
              </button>
            ))}
            {demo && mode === "login" && (
              <>
                <button className="primary" onClick={() => run(async () => { await localSignIn("demo"); done(); })}><Icon name="user" />Continue as demo user</button>
                <small>Demo account · No password · Fictional data only</small>
              </>
            )}
            {!supabase && <small>{local ? "Accounts are stored only on this computer." : "No email server here. Reset with: python -m localauth reset <email>"}</small>}
            {notice && <p>{notice}</p>}
            <Err error={error} />
            {mode !== "login" ? <p className="links"><Link href="/login" className="link">Back to sign in</Link></p> : <p className="links"><Link href="/signup" className="link">Create account</Link> · <Link href="/forgot-password" className="link">Forgot password?</Link></p>}
          </div>
        </section>
        <Engine />
      </div>
    </Welcome>
  );
}
