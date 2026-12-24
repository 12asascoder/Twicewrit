import { createClient } from "@supabase/supabase-js";

export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY; // public by design; row level security protects data
export const supabase = url && key ? createClient(url, key) : null;
/** OAuth buttons appear only for providers the deployment has configured. */
export const oauthProviders = (process.env.NEXT_PUBLIC_OAUTH_PROVIDERS ?? "").split(",").filter(Boolean) as ("google" | "azure" | "apple")[];

/** Without Supabase, sign-in is handled by the local service in localauth/. */
export const AUTH = process.env.NEXT_PUBLIC_AUTH_URL ?? "http://localhost:8098";
const LOCAL = "tw-token";

export async function token(): Promise<string | null> {
  const local = sessionStorage.getItem(LOCAL);
  if (local) return local;
  return (await supabase?.auth.getSession())?.data.session?.access_token ?? null;
}

const keep = (t: string) => sessionStorage.setItem(LOCAL, t);

/** Calls the local sign-in service. A returned token becomes the current session. */
export async function authCall<T = any>(path: string, body?: unknown, method = body === undefined ? "GET" : "POST"): Promise<T> {
  const t = sessionStorage.getItem(LOCAL);
  const res = await fetch(AUTH + path, {
    method, body: body === undefined ? undefined : JSON.stringify(body),
    headers: { "Content-Type": "application/json", ...(t && { Authorization: `Bearer ${t}` }) },
  }).catch(() => { throw new Error("The sign-in service is not running (make auth)."); });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, typeof data.detail === "string" ? data.detail : "Check what you entered.");
  if (data.token) keep(data.token);
  return data;
}

export const localSignIn = (path: "login" | "signup" | "demo", body?: unknown) => authCall<{ mfa_required?: boolean }>(`/${path}`, body ?? {});

export async function signOut() {
  sessionStorage.removeItem(LOCAL);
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
