// QA screenshots: load each URL like a11ymend does (same User-Agent, viewport, headless
// Chromium, waitUntil "load") and save what the page shows. Banners are not dismissed.
//
// Usage: node screenshot.mjs <urls.txt> <out-dir> [--timeout 45000]
// Per URL: <host>-viewport.png (first 1280x800, roughly what axe saw first), <host>-full.png
// (whole page, capped at 8000 px tall) and a line in <out-dir>/screenshots.json.

import { readFile, writeFile, mkdir } from "node:fs/promises";
import { chromium } from "playwright";
import { USER_AGENT, DEFAULT_VIEWPORT } from "@a11ymend/core";

const [listPath, outDir] = process.argv.slice(2);
const ti = process.argv.indexOf("--timeout");
const timeout = ti > 0 ? Number(process.argv[ti + 1]) : 45000;
if (!listPath || !outDir) {
  console.error("usage: node screenshot.mjs <urls.txt> <out-dir> [--timeout ms]");
  process.exit(2);
}
const urls = (await readFile(listPath, "utf8")).split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
await mkdir(outDir, { recursive: true });
const browser = await chromium.launch({ headless: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const records = [];
for (const [i, url] of urls.entries()) {
  const host = new URL(url).hostname;
  const rec = { url, takenAt: new Date().toISOString(), chromiumVersion: browser.version() };
  const context = await browser.newContext({ userAgent: USER_AGENT, viewport: DEFAULT_VIEWPORT, bypassCSP: true });
  try {
    const page = await context.newPage();
    const res = await page.goto(url, { waitUntil: "load", timeout });
    rec.httpStatus = res ? res.status() : null;
    rec.finalUrl = page.url();
    await page.screenshot({ path: `${outDir}/${host}-viewport.png` });
    const height = await page.evaluate(() => document.documentElement.scrollHeight);
    await page.screenshot({
      path: `${outDir}/${host}-full.png`,
      fullPage: height <= 8000,
      ...(height > 8000 ? { clip: { x: 0, y: 0, width: DEFAULT_VIEWPORT.width, height: 8000 } } : {}),
    });
    Object.assign(rec, await page.evaluate(() => ({
      title: document.title,
      elementCount: document.getElementsByTagName("*").length,
      bodyTextLength: (document.body?.innerText ?? "").trim().length,
      pageHeight: document.documentElement.scrollHeight,
    })));
    rec.status = "ok";
  } catch (err) {
    rec.status = "failed";
    rec.error = String(err?.message ?? err).split("\n")[0];
  } finally {
    await context.close().catch(() => {});
  }
  records.push(rec);
  console.log(`${rec.status} ${url}`);
  if (i < urls.length - 1) await sleep(3000 + Math.random() * 5000); // same pacing as the scan
}
await browser.close();
await writeFile(`${outDir}/screenshots.json`, JSON.stringify(records, null, 1));
