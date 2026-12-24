import { createClient } from "@supabase/supabase-js";

export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY; // public by design; row level security protects data
export const supabase = url && key ? createClient(url, key) : null;
/** OAuth buttons appear only for providers the deployment has configured. */
export const oauthProviders = (process.env.NEXT_PUBLIC_OAUTH_PROVIDERS ?? "").split(",").filter(Boolean) as ("google" | "azure" | "apple")[];

const DEMO = "tw-demo-token";

export async function token(): Promise<string | null> {
  const demo = sessionStorage.getItem(DEMO);
  if (demo) return demo;
  return (await supabase?.auth.getSession())?.data.session?.access_token ?? null;
}

export async function demoSignIn() {
  const res = await fetch(`${API}/auth/demo`, { method: "POST" });
  if (!res.ok) throw new Error("Demo sign-in is turned off on this server.");
  sessionStorage.setItem(DEMO, (await res.json()).token);
}

export async function signOut() {
  sessionStorage.removeItem(DEMO);
  await supabase?.auth.signOut();
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function api<T = any>(path: string, method = "GET", body?: unknown): Promise<T> {
  const t = await token();
  if (!t) throw new ApiError(401, "Sign in to continue.");
  const res = await fetch(API + path, {
    method,
    headers: { Authorization: `Bearer ${t}`, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, typeof data.detail === "string" ? data.detail : "The request was not accepted.");
  return data;
}

export type Company = { id: string; name: string; slug: string; role: string; permissions: string[] };
export type Me = { id: string; demo: boolean; profile: { email: string; full_name: string; last_company_id: string | null }; companies: Company[] };
