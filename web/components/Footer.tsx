"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import s from "@/app/product/product.module.css";
import { Icon } from "./ui";

const REPO = "https://github.com/12asascoder/Twicewrit";
const COLUMNS: [string, [string, string][]][] = [
  ["Product", [["Inside Twicewrit", "/product#inside"], ["Try to break it", "/product#demo"], ["Features", "/product#features"], ["Request access", "/product#access"]]],
  ["Project", [["GitHub", REPO], ["What is built", `${REPO}/blob/main/docs/IMPLEMENTATION_STATUS.md`], ["Evaluation report", `${REPO}/blob/main/evals/report.md`]]],
  ["Legal", [["Privacy", "/privacy"], ["License", `${REPO}/blob/main/LICENSE`]]],
];

function ThemeSwitch() {
  const [theme, setTheme] = useState("");
  useEffect(() => setTheme(document.documentElement.dataset.theme ?? "light"), []);
  return (
    <div className={s.themes} role="group" aria-label="Appearance">
      {(["light", "dark"] as const).map((t) => (
        <button key={t} type="button" aria-label={t === "light" ? "Light" : "Dark"} aria-pressed={theme === t} onClick={() => { document.documentElement.dataset.theme = t; localStorage.setItem("tw-theme", t); setTheme(t); }}>
          <Icon name={t === "light" ? "sun" : "moon"} />
        </button>
      ))}
    </div>
  );
}

export function Footer() {
  return (
    <footer className={s.foot}>
      <div className={s.footTop}>
        <div>
          <p className={s.footLine}>Every change,<br />checked twice.</p>
          <p className={s.copy}>© 2026 Twicewrit contributors.</p>
          <ThemeSwitch />
        </div>
        {COLUMNS.map(([title, links]) => (
          <div key={title}>
            <h3>{title}</h3>
            <ul>{links.map(([name, to]) => <li key={name}><Link href={to}>{name}</Link></li>)}</ul>
          </div>
        ))}
      </div>
      <div className={s.word} aria-hidden="true">twicewrit</div>
    </footer>
  );
}
