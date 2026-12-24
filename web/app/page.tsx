import Link from "next/link";
import { ThemeToggle } from "@/components/ui";
import s from "./landing.module.css";

const STEPS = ["Contract check", "Second opinion", "Dry run", "Approval", "Commit", "Verify", "Ledger entry"];
const REASONS: [string, string][] = [
  ["Every AI change is checked before it happens", "The assistant proposes, then contracts check the request, a dry run shows what would change, and risky changes wait for a person. Nothing is written until those pass."],
  ["And checked again after", "The result is compared with what was promised. If it does not match, the change is undone and the record says so."],
  ["A ledger you can inspect", "Each step is chained by hash, so an edited or missing entry is detectable."],
  ["Each company sees only its own data", "Roles and database row level security separate companies. Employees, engineers, managers and auditors see different things."],
  ["AEGIS in front of your applications", "A gateway scores requests, sends anonymous probes to sandboxed decoys with invented data, and raises incidents for an administrator."],
  ["Runs on your own machine", "Local sign-in, local database and our own model server. No outside account is needed to try it."],
];
const QUESTIONS: [string, string][] = [
  ["Does it need a cloud account or an API key?", "No. Sign-in, database and the assistant run locally. The assistant needs a local model; without one it reports failure instead of pretending."],
  ["Can the AI change things on its own?", "Only through the verified pipeline, within the permissions of the person asking, and risky actions wait for approval."],
  ["What happens to someone who attacks a protected application?", "In enforce mode anonymous read-only probes get invented data from an isolated decoy. Anything signed in or sensitive is challenged or refused. Nothing is ever attacked back."],
  ["Is it ready for production?", "Not yet. It has automated tests and local measurements, but no independent security review or production load testing."],
];

const Mark = () => (
  <svg viewBox="0 0 36 36" className={s.mark} aria-hidden="true">
    <defs><linearGradient id="m" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#9fe0f5" /><stop offset="1" stopColor="#8f9bf7" /></linearGradient></defs>
    {[24, 18, 12].map((y) => <path key={y} fill="url(#m)" stroke="var(--paper)" strokeWidth="1.6" d={`M0 ${y} 18 ${y + 10} 36 ${y} 18 ${y - 10}Z`} />)}
  </svg>
);

const List = ({ items }: { items: [string, string][] }) => (
  <div>{items.map(([q, a], i) => <details key={q} className={s.row} name={items[0][0]} open={i === 0}><summary>{q}</summary><p>{a}</p></details>)}</div>
);

export default function Page() {
  return (
    <div className={s.page}>
      <nav className={s.nav}>
        <b className={s.brand}>Twicewrit</b>
        <div><ThemeToggle /><Link href="/login" className={`${s.pill} ${s.dark}`}>Open Twicewrit</Link></div>
      </nav>

      <div className={s.hero}>
        <h1><span>Meet</span><span><Mark />Twicewrit</span></h1>
        <p>An IT service desk where an AI assistant does the work, and every change it makes is checked twice, approved when it matters and written to a ledger.</p>
        <div className={s.actions}>
          <Link href="/signup" className={`${s.pill} ${s.dark}`}>Create a local account</Link>
          <Link href="/login" className={`${s.pill} ${s.light}`}>Try the demo</Link>
        </div>
        <figure className={s.stage}>
          <div className={s.note}><b>Request</b>Assign ticket T-0001 to the network engineer on duty.</div>
          <div className={s.screen}>
            {STEPS.map((step, i) => <div key={step} style={{ animationDelay: `${i * 0.5}s` }}><i />{step}</div>)}
          </div>
          <figcaption>Illustration of the pipeline, not live data.</figcaption>
        </figure>
      </div>

      <div className={s.ticker} aria-hidden="true"><div>{[...STEPS, ...STEPS, ...STEPS, ...STEPS].map((step, i) => <span key={i}>{step}</span>)}</div></div>

      <section className={s.tint}>
        <h2>Trust what your AI changes</h2>
        <div className={s.wide}>
          <Link href="/signup" className={`${s.pill} ${s.dark}`}>Get started</Link>
          <Link href="/login" className={`${s.pill} ${s.light}`}>Sign in</Link>
        </div>
        <List items={REASONS} />
      </section>

      <section>
        <h2>Frequently asked questions</h2>
        <List items={QUESTIONS} />
      </section>

      <footer className={s.foot}>
        <div><Link href="/login">Sign in</Link><a href="https://github.com/12asascoder/Twicewrit">GitHub</a><span>Every action, verified.</span></div>
        <strong aria-hidden="true">Twicewrit</strong>
      </footer>
    </div>
  );
}
