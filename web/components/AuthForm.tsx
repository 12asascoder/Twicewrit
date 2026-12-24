"use client";
import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import s from "@/app/entry.module.css";
import { API, localSignIn, oauthProviders, supabase } from "@/lib/api";
import { passkeySignIn } from "@/lib/passkey";
import { Brand, Layers } from "./Brand";
import { Engine, Err, ThemeToggle } from "./ui";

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
const titles = { login: "Sign in to Twicewrit", signup: "Create account", "verify-email": "Verify your email", "forgot-password": "Reset password", "reset-password": "Choose a new password" };

export function AuthForm({ mode }: { mode: Mode }) {
  const router = useRouter();
  const [demo, setDemo] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const [notice, setNotice] = useState("");
  const [code, setCode] = useState<string | null>(null);
  const [pending, setPending] = useState<object | null>(null); // local password accepted, code still needed
  const { register, handleSubmit, formState } = useForm<{ email: string; password: string }>({ resolver: zodResolver(schemas[mode]) as any });
  useEffect(() => { fetch(`${API}/health`).then((r) => r.json()).then((h) => setDemo(h.demo)).catch(() => setError(new Error("The API is not reachable."))); }, []);

  const done = () => router.push(sessionStorage.getItem("tw-next") ?? "/workspaces");
  const run = async (fn: () => Promise<unknown>) => { setError(null); try { await fn(); } catch (e) { setError(e as Error); } };
  const must = async <T extends { error: Error | null }>(p: Promise<T>) => { const r = await p; if (r.error) throw r.error; return r; };

  const local = !supabase && (mode === "login" || mode === "signup");
  const submit = handleSubmit((v) => run(async () => {
    if (!supabase) {
      if ((await localSignIn(mode as "login" | "signup", v)).mfa_required) { setPending(v); setCode(""); } else done();
      return;
    }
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
    if (pending) { await localSignIn("login", { ...pending, code }); done(); return; }
    const factor = (await must(supabase!.auth.mfa.listFactors())).data!.totp[0];
    await must(supabase!.auth.mfa.challengeAndVerify({ factorId: factor.id, code: code! }));
    done();
  });

  const button = mode === "login" ? "Sign in" : titles[mode];
  return (
    <div className={`${s.entry} ${s.screen}`}>
      <div className={s.bar}>
        <Link href="/"><Brand /></Link>
        <div className={s.right}>{demo && <span>Demo mode</span>}<ThemeToggle /></div>
      </div>
      <div className={s.split}>
        <div className={s.picture}><Engine /></div>
        <div>
          <div className={s.card}>
            <Layers className={s.icon} />
            <h1>{code === null ? titles[mode] : "Enter your code"}</h1>
            {code !== null && (
              <form onSubmit={(e) => { e.preventDefault(); void verifyMfa(); }}>
                <label>Authenticator or recovery code<input autoFocus autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} /></label>
                <button className={s.primary}>Verify</button>
              </form>
            )}
            {(supabase || local) && code === null && (
              <form onSubmit={submit} noValidate>
                {mode !== "reset-password" && <label>Email<input type="email" autoComplete="email" {...register("email")} /></label>}
                {["login", "signup", "reset-password"].includes(mode) && <label>Password<input type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} {...register("password")} /></label>}
                {(formState.errors.email || formState.errors.password) && <p className="error">{formState.errors.email?.message ?? formState.errors.password?.message}</p>}
                <button className={s.primary} disabled={formState.isSubmitting}>{button}</button>
              </form>
            )}
            {code === null && mode === "login" && (
              <>
                <hr />
                {supabase && oauthProviders.map((p) => (
                  <button key={p} className={s.outline} onClick={() => supabase!.auth.signInWithOAuth({ provider: p, options: { redirectTo: `${location.origin}/workspaces` } })}>
                    Continue with {p === "azure" ? "Microsoft" : p === "apple" ? "Apple" : "Google"}
                  </button>
                ))}
                {!supabase && <button className={s.outline} onClick={() => run(async () => { await passkeySignIn(); done(); })}>Sign in with a passkey</button>}
                {demo && (
                  <>
                    <button className={s.outline} onClick={() => run(async () => { await localSignIn("demo"); done(); })}>Continue as demo user</button>
                    <small>No password needed. The demo uses fictional data only.</small>
                  </>
                )}
              </>
            )}
            {!supabase && !local && <small>No email server here. Reset with: python -m localauth reset &lt;email&gt;</small>}
            {notice && <p>{notice}</p>}
            <Err error={error} />
          </div>
          <p className={s.under}>
            {mode === "login" ? <>New here? <Link href="/signup" className="link">{supabase ? "Create account" : "Create a local account"}</Link> · <Link href="/forgot-password" className="link">Forgot password?</Link></>
              : <Link href="/login" className="link">Back to sign in</Link>}
          </p>
        </div>
      </div>
    </div>
  );
}
