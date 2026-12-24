"use client";
import { motion } from "framer-motion";
import { useEffect, useRef, useState } from "react";

const paths: Record<string, string> = {
  settings: "M4 7h5m4 0h7M4 17h9m4 0h3M9 7a2 2 0 1 0 4 0 2 2 0 1 0-4 0M13 17a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
  pulse: "M1 12h5l4-9 4 18 4-9h5", stars: "M10 4Q10 13 2 14Q10 15 10 23Q11 15 19 14Q11 13 10 4ZM19 1v7M15.5 4.5h7",
  layers: "M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5", down: "M6 9l6 6 6-6", close: "M6 6l12 12M6 18L18 6", next: "M9 6l6 6-6 6",
  Verified: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M7 12l3 3 7-7", user: "M15 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M3 21a8 7 0 0 1 16 0M20 7v6m-3-3h6",
  ticket: "M2 5h20v5a2 2 0 0 0 0 4v5H2v-5a2 2 0 0 0 0-4zM15 6v2m0 3v2m0 3v2", home: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  menu: "M3 6h18M3 12h18M3 18h18", plus: "M12 4v16M4 12h16", ledger: "M5 3h14v18H5zM9 8h6M9 12h6M9 16h4",
  sun: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M19 5l-2 2M7 17l-2 2", moon: "M20 14A8 8 0 1 1 10 4a7 7 0 0 0 10 10z",
  team: "M12 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M1 21a7 7 0 0 1 14 0M16 4q7 4 0 8M18 15q4 1 4 6", chart: "M4 20V9M12 20V3M20 20v-7",
};

export const Icon = ({ name }: { name: string }) => <svg viewBox="0 0 24 24" aria-hidden="true"><path d={paths[name]} /></svg>;

export function ThemeToggle() {
  const [theme, setTheme] = useState("light");
  useEffect(() => setTheme(document.documentElement.dataset.theme ?? "light"), []);
  const next = theme === "dark" ? "light" : "dark";
  return (
    <button type="button" className="round" aria-label={`Switch to ${next} mode`} title={`Switch to ${next} mode`} onClick={() => {
      document.documentElement.dataset.theme = next;
      localStorage.setItem("tw-theme", next);
      setTheme(next);
    }}>
      <Icon name={next === "dark" ? "moon" : "sun"} />
    </button>
  );
}

export const Logo = () => (
  <div className="logo">
    <svg viewBox="0 0 36 36"><path fill="#0051ce" d="M0 24 18 34 36 24 18 14Z" /><path fill="#3187ff" stroke="#f7faff" strokeWidth="2" d="M0 18 18 28 36 18 18 8Z" /><path fill="#0875ff" stroke="#f7faff" strokeWidth="2" d="M0 12 18 22 36 12 18 2Z" /></svg>
    Twicewrit
  </div>
);

export function Engine({ children, className = "" }: { children?: React.ReactNode; className?: string }) {
  return (
    <div className="art">
      <div className={`model ${className}`} aria-label="Verification stack">
        {[["base", 1], ["core", 0], ["guard", -1]].map(([n, level]) => <img key={n} src={`/${n}.png`} alt="" style={{ "--level": level } as React.CSSProperties} />)}
      </div>
      {children}
    </div>
  );
}

export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: React.ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { if (!ref.current?.open) ref.current?.showModal(); }, []);
  return (
    <dialog ref={ref} onClose={onClose}>
      <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ type: "spring", stiffness: 320, damping: 28 }}>
        <div className="row"><h2>{title}</h2><button className="round" aria-label="Close" onClick={onClose}><Icon name="close" /></button></div>
        {children}
      </motion.div>
    </dialog>
  );
}

export const Panel = ({ title, action, children }: { title: string; action?: React.ReactNode; children: React.ReactNode }) => (
  <section className="panel"><div className="row"><h2>{title}</h2>{action}</div>{children}</section>
);

export const Welcome = ({ demo, children }: { demo?: boolean; children: React.ReactNode }) => (
  <div className="welcome">
    <div className="row"><Logo /><div className="tools">{demo && <span className="tag"><i className="dot" />Demo mode</span>}<ThemeToggle /></div></div>
    {children}
    <footer>Every action, verified.</footer>
  </div>
);

export const Err = ({ error }: { error: unknown }) => (error ? <p className="error" role="alert">{(error as Error).message}</p> : null);
