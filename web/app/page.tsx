import Link from "next/link";
import { Brand } from "@/components/Brand";
import { Engine, ThemeToggle } from "@/components/ui";
import e from "./entry.module.css";
import s from "./landing.module.css";

const CARDS: [string, string][] = [
  ["Checked twice", "Each change the assistant makes is verified before it counts."],
  ["Approved when it matters", "Sensitive actions wait for a person to say yes."],
  ["Written to a ledger", "Every change leaves a record your team can read back."],
];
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

const List = ({ items }: { items: [string, string][] }) => (
  <div>{items.map(([q, a], i) => <details key={q} className={s.row} name={items[0][0]} open={i === 0}><summary>{q}</summary><p>{a}</p></details>)}</div>
);

export default function Page() {
  return (
    <div className={s.page}>
      <div className={`${e.entry} ${e.top}`}>
        <div className={e.navline}>
          <nav className={`${e.wrap} ${e.bar}`} style={{ position: "static", transform: "none", border: 0, background: "none", borderRadius: 0, padding: 0 }}>
            <Brand />
            <div className={e.right}><ThemeToggle /><Link href="/login" className="link">Sign in</Link></div>
          </nav>
        </div>
        <div className={`${e.wrap} ${e.hero}`}>
          <div>
            <h1>Meet Twicewrit.</h1>
            <h2>Every change, checked twice.</h2>
            <p>An IT service desk where an AI assistant does the work, and every change it makes is checked twice, approved when it matters and written to a ledger.</p>
            <div className={e.actions}>
              <Link href="/signup" className={e.primary}>Create a local account</Link>
              <Link href="/login" className={e.outline}>Try the demo</Link>
            </div>
          </div>
          <div className={e.picture}><Engine /></div>
        </div>
        <div className={e.cardsBand}>
          <div className={`${e.wrap} ${e.cards}`}>
            {CARDS.map(([title, text]) => <div key={title}><h3>{title}</h3><p>{text}</p></div>)}
          </div>
        </div>
      </div>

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
