// Page probe for the bot/consent heuristics. Not part of a11ymend; it only reads
// a11ymend's constants so it loads pages under exactly the same conditions
// (User-Agent, viewport, headless Chromium from the same locked Playwright).
//
// Usage: node probe.mjs <urls.txt> <out.json> [--concurrency 4] [--timeout 45000]
// Writes one record per URL: timing, HTTP status, final URL, title, element
// count, body text length, the first 600 characters of body text, and which
// known consent-banner selectors are present/visible. No HTML is stored.

import { readFile, writeFile, rename } from "node:fs/promises";
import { chromium } from "playwright";
import { USER_AGENT, DEFAULT_VIEWPORT, VERSION } from "@a11ymend/core";

const CONSENT_SELECTORS = [
  "#onetrust-banner-sdk",
  "#onetrust-consent-sdk",
  "#CybotCookiebotDialog",
  "#truste-consent-track",
  ".truste_box_overlay",
  "#usercentrics-root",
  "#didomi-host",
  ".qc-cmp2-container",
  "[id^='sp_message_container']",
  "#osano-cm-window",
  ".osano-cm-dialog",
  "#cmpbox",
  "[aria-label*='cookie' i][role='dialog']",
  "[class*='cookie-banner' i]",
  "[id*='cookie-banner' i]",
  "[class*='cookie-consent' i]",
  "[id*='cookie-consent' i]",
];

function arg(name, fallback) {
  const i = process.argv.indexOf(name);
  return i > 0 ? Number(process.argv[i + 1]) : fallback;
}

const [listPath, outPath] = process.argv.slice(2);
if (!listPath || !outPath) {
  console.error("usage: node probe.mjs <urls.txt> <out.json> [--concurrency n] [--timeout ms]");
  process.exit(2);
}
const concurrency = arg("--concurrency", 4);
const timeout = arg("--timeout", 45000);
const urls = (await readFile(listPath, "utf8"))
  .split(/\r?\n/)
  .map((l) => l.replace(/(^|\s)#.*$/, "").trim())
  .filter(Boolean);

const browser = await chromium.launch({ headless: true });
const meta = {
  probe: "sp500-a11y/probe.mjs",
  a11ymendVersion: VERSION,
  chromiumVersion: browser.version(),
  userAgent: USER_AGENT,
  viewport: DEFAULT_VIEWPORT,
  startedAt: new Date().toISOString(),
};

async function probe(url) {
  const started = new Date();
  const rec = { url, probedAt: started.toISOString() };
  const context = await browser.newContext({ userAgent: USER_AGENT, viewport: DEFAULT_VIEWPORT, bypassCSP: true });
  try {
    const page = await context.newPage();
    const response = await page.goto(url, { waitUntil: "load", timeout });
    rec.httpStatus = response ? response.status() : null;
    rec.finalUrl = page.url();
    const facts = await page.evaluate((selectors) => {
      const text = (document.body?.innerText ?? "").replace(/\s+/g, " ").trim();
      const consent = [];
      for (const sel of selectors) {
        let el = null;
        try {
          el = document.querySelector(sel);
        } catch {
          continue;
        }
        if (el) consent.push({ selector: sel, visible: el.checkVisibility ? el.checkVisibility() : true });
      }
      return {
        title: document.title ?? "",
        elementCount: document.getElementsByTagName("*").length,
        bodyTextLength: text.length,
        bodyTextHead: text.slice(0, 600),
        consent,
      };
    }, CONSENT_SELECTORS);
    Object.assign(rec, facts, { status: "ok" });
  } catch (err) {
    rec.status = "failed";
    rec.error = String(err?.message ?? err).split("\n")[0];
  } finally {
    rec.durationMs = Date.now() - started.getTime();
    await context.close().catch(() => {});
  }
  return rec;
}

const results = new Array(urls.length);
let next = 0;
await Promise.all(
  Array.from({ length: Math.min(concurrency, urls.length) }, async () => {
    while (next < urls.length) {
      const i = next++;
      results[i] = await probe(urls[i]);
      console.log(`${results[i].status === "ok" ? "ok" : "failed"} ${urls[i]}`);
    }
  }),
);
await browser.close();
meta.finishedAt = new Date().toISOString();
await writeFile(outPath + ".tmp", JSON.stringify({ meta, pages: results }, null, 1));
await rename(outPath + ".tmp", outPath);
