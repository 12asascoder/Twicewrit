"use client";
import { motion, MotionValue, useMotionValueEvent, useScroll, useTransform } from "framer-motion";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import s from "@/app/product/product.module.css";
import { API } from "@/lib/api";
import { Brand } from "./Brand";
import { Demo } from "./Demo";
import { PAGES, REPO } from "@/lib/site";
import { Footer } from "./Footer";

const Machine3D = dynamic(() => import("./Machine3D"), { ssr: false });

const STEPS: [string, string, string][] = [
  ["Preview", "See the change before it happens.", "The assistant’s request is checked against your rules and rehearsed first. You get the exact difference, and nothing has been written."],
  ["Approval", "It stops, and waits for you.", "Sensitive changes hold here until someone other than the requester says yes. No answer means no change."],
  ["Second check", "Then it proves the result.", "An independent copy of the rules makes the same change and compares. If they disagree, the change is undone where it can be, or handed to a person."],
  ["Ledger", "And it goes on the record.", "Every step is chained to the one before it, so an edited or missing entry shows."],
];

function Step({ i, progress }: { i: number; progress: MotionValue<number> }) {
  const [name, title, text] = STEPS[i], n = i + 1;
  const opacity = useTransform(progress, [n - 0.42, n - 0.26, n + 0.26, n + 0.42], [0, 1, 1, 0]);
  const y = useTransform(progress, [n - 0.42, n - 0.26, n + 0.26, n + 0.42], [36, 0, 0, -36]);
  return <motion.div className={s.step} data-side={i % 2 ? "left" : "right"} style={{ opacity, y }}><span>{name}</span><h2>{title}</h2><p>{text}</p></motion.div>;
}

function Inside({ onNight }: { onNight: (dark: boolean) => void }) {
  const box = useRef<HTMLElement>(null);
  const { scrollYProgress } = useScroll({ target: box, offset: ["start start", "end end"] });
  const progress = useTransform(scrollYProgress, [0, 1], [0, 5]);
  const night = useTransform(progress, [0.25, 0.7], [0, 1]);
  const intro = useTransform(progress, [0.08, 0.36], [1, 0]), rise = useTransform(progress, [0, 0.36], [0, -90]);
  const outro = useTransform(progress, [4.62, 4.85], [0, 1]);
  const [here, setHere] = useState(0);
  useMotionValueEvent(progress, "change", (p) => setHere(Math.round(p)));
  useEffect(() => {
    // the bar follows whatever is behind it
    const look = () => { const r = box.current?.getBoundingClientRect(); if (!r) return; onNight(-r.top / (r.height - innerHeight) > 0.09 && r.bottom > 40); };
    look(); addEventListener("scroll", look, { passive: true });
    return () => removeEventListener("scroll", look);
  }, [onNight]);
  // jumps to where that gate is at rest, which keeps the page usable without scrolling through it all
  const go = (n: number) => { const b = box.current!; scrollTo({ top: b.offsetTop + (b.offsetHeight - innerHeight) * n / 5, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); };
  return (
    <section ref={box} className={s.inside} id="inside">
      <div className={s.stage}>
        <motion.div className={s.night} style={{ opacity: night }} />
        <div className={s.canvas}><Machine3D progress={progress} follow label="A ticket passing through four gates: preview, approval, second check and ledger" /></div>
        <motion.div className={s.hero} style={{ opacity: intro, y: rise }} inert={here > 0}>
          <h1>Every change,<br />checked twice.</h1>
          <p>Twicewrit is an IT service desk where an AI assistant does the work, and has to prove it.</p>
          <div className={s.actions}><a className={s.pill} href="#access">Request early access</a><button type="button" className={s.more} onClick={() => go(1)}>Step inside</button></div>
        </motion.div>
        {STEPS.map((x, i) => <Step key={x[0]} i={i} progress={progress} />)}
        <motion.div className={s.outro} style={{ opacity: outro }}><h2>Four gates.<br />No shortcuts.</h2></motion.div>
        <div className={s.dots} data-on={here > 0 && here < 5} role="group" aria-label="Gates">
          {STEPS.map(([name], i) => <button key={name} type="button" aria-label={name} aria-current={here === i + 1} onClick={() => go(i + 1)} />)}
        </div>
      </div>
    </section>
  );
}

const Reveal = ({ children, className }: { children: React.ReactNode; className?: string }) => (
  <motion.div className={className} initial={{ opacity: 0, y: 40 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true, margin: "-12%" }} transition={{ duration: 0.8, ease: [0.25, 0.1, 0.25, 1] }}>{children}</motion.div>
);

/** The static copy cannot store anything, so the request goes through the visitor's own mail or GitHub account. */
function Contact() {
  const mail = process.env.NEXT_PUBLIC_ACCESS_EMAIL, ask = "Team or company:\n\nWhat would you hand to Twicewrit first?\n";
  const query = (body: string) => `${body}=${encodeURIComponent(ask)}`;
  const title = encodeURIComponent("Early access request");
  return (
    <div className={s.sent}>
      <b>{mail ? "Send us an email." : "Tell us on GitHub."}</b>
      <p>{mail ? "Your email app opens with a short message to fill in." : "This opens a short form to fill in. GitHub issues are public, so leave out private details."}</p>
      <a className={s.pill} href={mail ? `mailto:${mail}?subject=${title}&${query("body")}` : `${REPO}/issues/new?title=${title}&${query("body")}`}>Request early access</a>
    </div>
  );
}

function Access() {
  const [state, setState] = useState<"" | "sending" | "sent">(""), [error, setError] = useState("");
  const send = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const body = JSON.stringify(Object.fromEntries(new FormData(e.currentTarget)));
    setState("sending"); setError("");
    try {
      const r = await fetch(`${API}/early-access`, { method: "POST", headers: { "Content-Type": "application/json" }, body });
      if (r.ok) return setState("sent");
      setError(r.status === 422 ? "Check your name and email address." : r.status === 429 ? "Too many requests from here. Try again in an hour." : "Your request was not saved. Try again in a moment.");
    } catch { setError("Your request was not saved, because the server could not be reached. Try again in a moment."); }
    setState("");
  };
  return (
    <section className={s.access} id="access">
      <Reveal>
        <h2>Request early access.</h2>
        <p>Twicewrit is a working prototype. Tell us about your team and help shape what comes next.</p>
      </Reveal>
      {PAGES ? <Contact /> : state === "sent" ? <div className={s.sent} role="status"><b>Your request is in.</b><p>Until you hear from us, the full demo is open.</p><Link className={s.pill} href="/login">Open the full demo</Link></div> : (
        <form onSubmit={send}>
          <div className={s.pair}>
            <label>Name<input name="name" autoComplete="name" required maxLength={80} /></label>
            <label>Work email<input name="email" type="email" autoComplete="email" required /></label>
          </div>
          <label>Company (optional)<input name="company" autoComplete="organization" maxLength={120} /></label>
          <label>What would you hand to it first? (optional)<textarea name="note" rows={3} maxLength={1000} /></label>
          <label className={s.trap} aria-hidden="true">Website<input name="website" tabIndex={-1} autoComplete="off" /></label>
          {error && <p className={s.wrong} role="alert">{error}</p>}
          <button className={s.pill} disabled={state === "sending"}>{state === "sending" ? "Sending" : "Request early access"}</button>
          <small>We keep what you write here only to reply about early access. <Link href="/privacy">Privacy</Link></small>
        </form>
      )}
    </section>
  );
}

export function Product() {
  const [night, setNight] = useState(false);
  return (
    <div id={s.product}>
      <div className={s.bar} data-night={night}>
        <div>
          <Link href="/"><Brand /></Link>
          <div className={s.links}><a href="#inside">Inside</a><a href="#demo">Demo</a><a href="#features">Features</a>{!PAGES && <Link href="/login">Sign in</Link>}<a className={s.small} href="#access">Request access</a></div>
        </div>
      </div>
      <Inside onNight={setNight} />

      <section className={s.block} id="demo">
        <Reveal><h2>Go on. Try to break it.</h2><p className={s.lead}>Send a change through the gates. One of them has a bug planted in it.</p></Reveal>
        <Demo />
      </section>

      <section className={s.proof}>
        <Reveal>
          <p className={s.number}>0 of 124</p>
          <h2>unsafe changes got through.</h2>
          <p className={s.lead}>The same small model without the gates let 10 through.<sup>1</sup></p>
        </Reveal>
      </section>

      <section className={s.block} id="features">
        <Reveal><h2>Built for the whole desk.</h2></Reveal>
        <div className={s.tiles}>
          <Reveal className={`${s.tile} ${s.wide} ${s.dark}`}><h3>Attackers get a decoy.</h3><p>AEGIS sits in front of your applications and sends anonymous probes to a sealed copy filled with invented data.</p>
            <div className={s.paths} aria-hidden="true"><span>Your team</span><i /><b>Your app</b><span>A probe</span><i /><b>Decoy</b></div></Reveal>
          <Reveal className={s.tile}><h3>It looks for trouble.</h3><p>Scheduled scans check records, assets and Twicewrit itself. Each finding waits for an admin.</p>
            <div className={s.found} aria-hidden="true"><span>Certificate expires in 9 days</span><span>Admin has no second factor</span></div></Reveal>
          <Reveal className={s.tile}><h3>Companies never mix.</h3><p>Separation is enforced by the database, not only by the app.</p>
            <div className={s.walls} aria-hidden="true"><i /><i /><i /></div></Reveal>
          <Reveal className={`${s.tile} ${s.wide}`}><h3>It runs on your computer.</h3><p>Sign-in, database and model all run locally. No cloud account needed. Add a passkey or authenticator codes to lock it down.</p>
            <div className={s.local} aria-hidden="true"><span>Sign-in</span><span>Database</span><span>Model</span></div></Reveal>
        </div>
      </section>

      <Access />
      <div className={s.notes}><p>1. Our own test on December 25, 2026: 124 written scenarios on fictional data, run once each with a fine-tuned 4-billion-parameter model. Zero in 124 is consistent with a true rate of up to 3%. The model reached the right final result in 70% of them. <a href="https://github.com/12asascoder/Twicewrit/blob/main/evals/report.md">Read the report</a></p></div>
      <Footer />
    </div>
  );
}
