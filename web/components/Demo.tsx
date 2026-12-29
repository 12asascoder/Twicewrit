"use client";
import { animate, useMotionValue, useReducedMotion } from "framer-motion";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import s from "@/app/product/product.module.css";
import { DEMO } from "@/lib/site";
import type { Tone } from "./Machine3D";

const Machine3D = dynamic(() => import("./Machine3D"), { ssr: false });
const GATES = ["Preview", "Approval", "Second check", "Ledger"];
/** What the pipeline does for each kind of change. The words are scripted; the rules are the product's. */
const CASES = [
  { name: "An everyday change", ask: "Assign T-0142 to Maya Chen.", hold: false, bug: false,
    says: ["Assignee becomes Maya Chen. Status becomes in progress. Nothing else.", "Low risk, so nobody has to wait.", "The result matches the preview.", "Saved with a link to the entry before it."] },
  { name: "A sensitive one", ask: "Close T-0087.", hold: true, bug: false,
    says: ["Status becomes closed. A closed ticket stays closed.", "Approved by you.", "The result matches the preview.", "Saved, with the name of the person who approved it."] },
  { name: "One with a hidden bug", ask: "Reopen T-0004.", hold: false, bug: true,
    says: ["Status becomes in progress. Nothing else.", "Low risk, so nobody has to wait.", "The assignee was wiped too. That was never in the preview, so the change is undone.", "The mistake and the undo are both on record."] },
];

export function Demo() {
  const [pick, setPick] = useState(0), [step, setStep] = useState(0), [declined, setDeclined] = useState(false);
  const progress = useMotionValue(0), quick = useReducedMotion(), timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const c = CASES[pick], waiting = c.hold && step === 2 && !declined, done = step > 4 || declined;
  const running = step > 0 && !done && !waiting;
  const tone: Tone = waiting ? "waiting" : c.bug && step === 3 ? "wrong" : "calm";

  const move = (n: number) => { setStep(n); animate(progress, Math.min(n, 4), { duration: quick ? 0 : 0.9, ease: [0.4, 0, 0.2, 1] }); };
  const reset = (i = pick) => { clearTimeout(timer.current); setPick(i); setDeclined(false); move(0); };
  useEffect(() => {
    if (!running) return;
    timer.current = setTimeout(() => move(step + 1), c.bug && step === 3 ? 3200 : 1900);
    return () => clearTimeout(timer.current);
  }, [step, running]);

  const mark = (i: number) => (declined && i === 1 ? "no" : step < i + 1 || (declined && i > 1) ? "" : i === 1 && waiting ? "wait" : c.bug && i === 2 ? "no" : "yes");
  return (
    <div className={s.demo}>
      <div className={s.demoStage}><Machine3D progress={progress} tone={tone} label="The four gates, with the ticket at the current one" /></div>
      <div className={s.demoSide}>
        <div className={s.choices} role="group" aria-label="Choose a change">
          {CASES.map((x, i) => <button key={x.name} type="button" aria-pressed={pick === i} onClick={() => reset(i)}>{x.name}</button>)}
        </div>
        <p className={s.ask}>“{c.ask}”</p>
        <ol className={s.gates} aria-live="polite">
          {GATES.map((g, i) => {
            const m = mark(i);
            return (
              <li key={g} data-mark={m}>
                <i aria-hidden="true">{m === "yes" ? "✓" : m === "no" ? "!" : i + 1}</i>
                <div><b>{g}</b>{m && <span>{m === "wait" ? "This one needs a person. Your call." : declined && i === 1 ? "You said no. Nothing was written." : c.says[i]}</span>}</div>
              </li>
            );
          })}
        </ol>
        <div className={s.actions}>
          {step === 0 && <button type="button" className={s.pill} onClick={() => move(1)}>Send it through</button>}
          {waiting && <><button type="button" className={s.pill} onClick={() => move(3)}>Approve</button><button type="button" className={s.ghost} onClick={() => setDeclined(true)}>Decline</button></>}
          {running && <button type="button" className={s.pill} disabled>Checking</button>}
          {done && <button type="button" className={s.pill} onClick={() => reset()}>Start again</button>}
          <Link href={DEMO[1]} className={s.more}>{DEMO[0]}</Link>
        </div>
        <small>A scripted walkthrough with made-up tickets. The full demo runs the real pipeline.</small>
      </div>
    </div>
  );
}
