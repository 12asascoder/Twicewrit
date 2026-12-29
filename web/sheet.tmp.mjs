import { chromium } from "@playwright/test";
const [dir, out, c, f, w, h] = process.argv.slice(2);
const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: +w, height: +h } });
await p.goto(`file://${dir}/sheet.html?c=${c}&f=${f}`); await p.waitForTimeout(500); await p.screenshot({ path: `${dir}/${out}.png` }); await b.close();
