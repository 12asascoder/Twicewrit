/** Browser side of passkeys. They only work on http://localhost, which is the point here. */
import { authCall } from "./api";

const bytes = (v: string) => Uint8Array.from(atob(v.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
const text = (v: ArrayBuffer) => btoa(String.fromCharCode(...new Uint8Array(v))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

export async function addPasskey(password: string, name: string) {
  const o = await authCall("/passkeys/register/start", { password });
  const made = (await navigator.credentials.create({
    publicKey: {
      challenge: bytes(o.challenge), rp: { id: o.rp_id, name: "Twicewrit" },
      user: { id: new TextEncoder().encode(o.user_id), name: o.email, displayName: o.name },
      pubKeyCredParams: [{ type: "public-key", alg: -7 }, { type: "public-key", alg: -257 }],
      authenticatorSelection: { residentKey: "required", userVerification: "required" },
      excludeCredentials: o.exclude.map((id: string) => ({ type: "public-key", id: bytes(id) })),
    },
  })) as PublicKeyCredential;
  const r = made.response as AuthenticatorAttestationResponse;
  await authCall("/passkeys/register", { id: made.id, name, public_key: text(r.getPublicKey()!), client_data: text(r.clientDataJSON), authenticator_data: text(r.getAuthenticatorData()) });
}

export async function passkeySignIn() {
  const o = await authCall("/passkeys/login/start", {});
  const used = (await navigator.credentials.get({ publicKey: { challenge: bytes(o.challenge), rpId: o.rp_id, userVerification: "required" } })) as PublicKeyCredential;
  const r = used.response as AuthenticatorAssertionResponse;
  await authCall("/passkeys/login", { id: used.id, client_data: text(r.clientDataJSON), authenticator_data: text(r.authenticatorData), signature: text(r.signature) });
}
