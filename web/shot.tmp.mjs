import { chromium } from "@playwright/test";
const out = process.argv[2], [w, h, theme, tag] = [+process.argv[3], +process.argv[4], process.argv[5], process.argv[6]];
const b = await chromium.launch({ args: ["--use-angle=metal", "--enable-gpu"] });
const p = await b.newPage({ viewport: { width: w, height: h }, colorScheme: theme });
p.on("console", (m) => ["error", "warning"].includes(m.type()) && console.log(m.type(), m.text().slice(0, 300)));
p.on("pageerror", (e) => console.log("PAGEERROR", e.message.slice(0, 300)));
await p.goto("http://localhost:3000/product"); await p.waitForSelector("canvas"); await p.waitForTimeout(3500);
const span = await p.evaluate(() => { const e = document.getElementById("inside"); return [e.offsetTop, e.offsetHeight - innerHeight]; });
for (const n of [0, 1, 2, 3, 4, 5]) {
  await p.evaluate((y) => scrollTo(0, y), span[0] + span[1] * n / 5); await p.waitForTimeout(1800);
  await p.screenshot({ path: `${out}/${tag}-s${n}.png` });
}
for (const [id, name] of [["demo", "demo"], ["features", "feat"], ["access", "access"]]) {
  await p.evaluate((i) => document.getElementById(i).scrollIntoView(), id); await p.waitForTimeout(1500);
  if (name === "demo") { await p.getByRole("button", { name: "One with a hidden bug" }).click(); await p.getByRole("button", { name: "Send it through" }).click(); await p.waitForTimeout(6000); }
  await p.screenshot({ path: `${out}/${tag}-${name}.png` });
}
await p.evaluate(() => scrollTo(0, document.body.scrollHeight)); await p.waitForTimeout(1000);
await p.screenshot({ path: `${out}/${tag}-foot.png` });
console.log("overflow", await p.evaluate(() => document.documentElement.scrollWidth - innerWidth));
await b.close();
