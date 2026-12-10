// Page probe for the bot/consent heuristics. Not part of a11ymend; it only reads
// a11ymend's constants so it loads pages under exactly the same conditions
// (User-Agent, viewport, headless Chromium from the same locked Playwright).
//
// Usage: node probe.mjs <urls.txt> <out.json> [--concurrency 4] [--timeout 45000]
//          [--delay-min 0 --delay-max 0] [--jsonl]
// Writes one record per URL: timing, HTTP status, final URL, title, element
// count, body text length, the first 600 characters of body text, which known
// consent-banner selectors are present/visible, and consent dialogs found by
// structure and text (see consentDialogs below) with the share of the first
// screen they cover. No HTML is stored.
// --delay-*: random pause in ms after each page, per lane (pacing for long runs).
// --jsonl:   append each record to <out.json> as one JSON line as soon as it is
//            done, and skip URLs already in the file (resumable).

import { readFile, writeFile, rename, appendFile } from "node:fs/promises";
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
const delayMin = arg("--delay-min", 0);
const delayMax = arg("--delay-max", delayMin);
const jsonl = process.argv.includes("--jsonl");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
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
      // ---- consent dialogs: structure + text, including open shadow roots ----
      const vw = window.innerWidth, vh = window.innerHeight;
      const TEXT = /cookie|consent/i;
      const all = [];
      const walk = (root) => {
        for (const el of root.querySelectorAll("*")) {
          all.push(el);
          if (el.shadowRoot) walk(el.shadowRoot);
        }
      };
      walk(document);
      const visible = (el) => {
        if (el.checkVisibility && !el.checkVisibility({ opacityProperty: true, visibilityProperty: true })) return false;
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
      };
      const textOf = (el) => (el.innerText || el.textContent || "") + (el.shadowRoot ? el.shadowRoot.textContent || "" : "");
      const isLayer = (el) => {
        const pos = getComputedStyle(el).position;
        return pos === "fixed" || pos === "sticky";
      };
      const structural = (el) =>
        el.getAttribute("role") === "dialog" || el.getAttribute("role") === "alertdialog" ||
        el.getAttribute("aria-modal") === "true" || (el.tagName === "DIALOG" && el.open);
      const dialogs = all.filter((el) => (structural(el) || isLayer(el)) && visible(el) && TEXT.test(textOf(el).slice(0, 5000)));
      // keep outermost matches only
      const outer = dialogs.filter((el) => !dialogs.some((o) => o !== el && o.contains(el)));
      const fullScreenLayers = all.filter((el) => {
        if (!isLayer(el) || !visible(el)) return false;
        const r = el.getBoundingClientRect();
        const w = Math.min(r.right, vw) - Math.max(r.left, 0), h = Math.min(r.bottom, vh) - Math.max(r.top, 0);
        return w > 0 && h > 0 && (w * h) / (vw * vh) >= 0.9 && !TEXT.test(textOf(el).slice(0, 200)) ? true : false;
      });
      const inside = (node, set) => {
        for (let n = node; n; n = n.parentNode || n.host) if (set.includes(n)) return true;
        return false;
      };
      let covered = 0, points = 0;
      for (let gx = 0; gx < 8; gx++) {
        for (let gy = 0; gy < 5; gy++) {
          points++;
          let top = document.elementFromPoint((gx + 0.5) * (vw / 8), (gy + 0.5) * (vh / 5));
          while (top && top.shadowRoot) {
            const deeper = top.shadowRoot.elementFromPoint((gx + 0.5) * (vw / 8), (gy + 0.5) * (vh / 5));
            if (!deeper || deeper === top) break;
            top = deeper;
          }
          if (!top) continue;
          // a point counts when the topmost element is the consent dialog, or a full-screen
          // backdrop layer shown together with a consent dialog
          if (inside(top, outer) || (outer.length && inside(top, fullScreenLayers))) covered++;
        }
      }
      const consentDialogs = outer.slice(0, 5).map((el) => {
        const r = el.getBoundingClientRect();
        return {
          tag: el.tagName.toLowerCase(), id: el.id || "", role: el.getAttribute("role") || "",
          ariaModal: el.getAttribute("aria-modal") === "true", position: getComputedStyle(el).position,
          rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
        };
      });
      return {
        consentDialogs,
        consentDialogViewportShare: covered / points,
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

let todo = urls;
if (jsonl) {
  let done = new Set();
  try {
    done = new Set((await readFile(outPath, "utf8")).split("\n").filter(Boolean).map((l) => JSON.parse(l).url));
  } catch {}
  todo = urls.filter((u) => !done.has(u));
  console.log(`${urls.length - todo.length} already probed, ${todo.length} to go`);
}
const results = new Array(todo.length);
let next = 0;
let finished = 0;
await Promise.all(
  Array.from({ length: Math.min(concurrency, todo.length) }, async () => {
    while (next < todo.length) {
      const i = next++;
      results[i] = await probe(todo[i]);
      finished++;
      if (jsonl) await appendFile(outPath, JSON.stringify({ ...results[i], chromiumVersion: meta.chromiumVersion, userAgent: USER_AGENT }) + "\n");
      console.log(`[${finished}/${todo.length}] ${results[i].status === "ok" ? "ok" : "failed"} ${todo[i]}`);
      if (delayMax > 0) await sleep(delayMin + Math.random() * (delayMax - delayMin));
    }
  }),
);
await browser.close();
meta.finishedAt = new Date().toISOString();
if (!jsonl) {
  await writeFile(outPath + ".tmp", JSON.stringify({ meta, pages: results }, null, 1));
  await rename(outPath + ".tmp", outPath);
}
