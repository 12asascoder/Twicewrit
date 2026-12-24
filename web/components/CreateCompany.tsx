"use client";
import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { api } from "@/lib/api";
import { useMe } from "@/lib/useMe";
import { Err, Welcome } from "./ui";

const schema = z.object({
  name: z.string().trim().min(1, "Enter a company name.").max(80),
  industry: z.string().max(80), size: z.string(),
  slug: z.string().regex(/^[a-z0-9][a-z0-9-]{1,40}$/, "Use 2–41 lowercase letters, numbers or hyphens."),
  departments: z.string(), invites: z.string(),
  role: z.enum(["admin", "it_manager", "engineer", "employee", "auditor"]),
  close_critical: z.boolean(), close_any: z.boolean(), book_oncall: z.boolean(), ai_enabled: z.boolean(),
});
type Values = z.infer<typeof schema>;
const steps: { title: string; fields: (keyof Values)[] }[] = [
  { title: "Your company", fields: ["name", "industry", "size"] },
  { title: "Workspace address", fields: ["slug"] },
  { title: "Departments", fields: ["departments"] },
  { title: "Invite teammates", fields: ["invites", "role"] },
  { title: "AI permissions and approvals", fields: [] },
];

export function CreateCompany() {
  const router = useRouter();
  const client = useQueryClient();
  const me = useMe();
  const [step, setStep] = useState(0);
  const [links, setLinks] = useState<{ email: string; url: string }[] | null>(null);
  const [company, setCompany] = useState("");
  const [error, setError] = useState<Error | null>(null);
  const { register, trigger, handleSubmit, formState } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { name: "", industry: "", size: "1-10", slug: "", departments: "IT support, Network, Hardware, Access", invites: "", role: "engineer", close_critical: true, close_any: false, book_oncall: true, ai_enabled: true },
  });

  const finish = handleSubmit(async (v) => {
    setError(null);
    try {
      const { id } = await api<{ id: string }>("/companies", "POST", { name: v.name, slug: v.slug, industry: v.industry, size: v.size, departments: v.departments.split(",").map((d) => d.trim()).filter(Boolean) });
      setCompany(id);
      await api(`/companies/${id}/settings`, "PUT", { ai_enabled: v.ai_enabled, approval_rules: (["close_critical", "close_any", "book_oncall"] as const).filter((k) => v[k]) });
      const out = [];
      for (const email of v.invites.split(/[\s,]+/).filter(Boolean)) {
        const { token } = await api<{ token: string }>(`/companies/${id}/invitations`, "POST", { email, role: v.role });
        out.push({ email, url: `${location.origin}/invite/${token}` });
      }
      await client.invalidateQueries({ queryKey: ["me"] });
      if (out.length) setLinks(out); else router.push(`/w/${id}`);
    } catch (e) { setError(e as Error); }
  });

  if (links) return (
    <Welcome demo={me.data?.demo}><section className="narrow"><h1>Invitation links</h1><p>Copy these now. Each works once and expires in seven days.</p>
      {links.map((l) => <label key={l.url} className="step">{l.email}<input className="ctrl" style={{ width: "100%" }} readOnly value={l.url} onFocus={(e) => e.target.select()} /></label>)}
      <button className="primary" onClick={() => router.push(`/w/${company}`)}>Open dashboard</button></section></Welcome>
  );

  const next = async () => { if (await trigger(steps[step].fields)) setStep(step + 1); };
  const problem = steps[step].fields.map((f) => formState.errors[f]?.message).find(Boolean);
  return (
    <Welcome demo={me.data?.demo}>
      <section className="narrow">
        <div className="eyebrow">Step {step + 1} of {steps.length}</div>
        <h1>{steps[step].title}</h1>
        <form onSubmit={(e) => { e.preventDefault(); void (step === steps.length - 1 ? finish() : next()); }} noValidate>
          <AnimatePresence mode="wait">
            <motion.div key={step} initial={{ opacity: 0, x: 24 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -24 }} transition={{ type: "spring", stiffness: 340, damping: 30 }}>
              {step === 0 && <><label>Company name<input className="ctrl" {...register("name")} /></label><label>Industry<input className="ctrl" {...register("industry")} /></label><label>Company size<select className="ctrl" {...register("size")}>{["1-10", "11-50", "51-200", "201-1000", "1000+"].map((s) => <option key={s}>{s}</option>)}</select></label></>}
              {step === 1 && <label>Workspace URL<input className="ctrl" placeholder="example-studios" {...register("slug")} /></label>}
              {step === 2 && <label>Departments, separated by commas<textarea className="ctrl" {...register("departments")} /></label>}
              {step === 3 && <><label>Email addresses (optional)<textarea className="ctrl" {...register("invites")} /></label><label>Their role<select className="ctrl" {...register("role")}>{["admin", "it_manager", "engineer", "employee", "auditor"].map((r) => <option key={r} value={r}>{r.replace("_", " ")}</option>)}</select></label></>}
              {step === 4 && ([["ai_enabled", "Allow AI actions"], ["close_critical", "Approve before closing critical tickets"], ["close_any", "Approve before closing any ticket"], ["book_oncall", "Approve on-call bookings"]] as const).map(([k, l]) => <label key={k} className="row">{l}<input type="checkbox" {...register(k)} /></label>)}
            </motion.div>
          </AnimatePresence>
          <p className="error">{problem}</p>
          <Err error={error} />
          <div className="buttons">
            {step > 0 && <button type="button" className="soft" onClick={() => setStep(step - 1)}>Back</button>}
            <button className="primary" disabled={formState.isSubmitting}>{step === steps.length - 1 ? "Create workspace" : "Continue"}</button>
          </div>
        </form>
      </section>
    </Welcome>
  );
}
