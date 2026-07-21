#!/usr/bin/env node
import { chromium } from "playwright";
import { writeFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { PLAYWRIGHT_VERSION, THREE_VERSION } from "./pinned.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..");
const outDir = join(root, ".browser");
mkdirSync(outDir, { recursive: true });

const execPath = chromium.executablePath();
const browser = await chromium.launch({ headless: true });
const version = browser.version();
await browser.close();

const meta = {
  playwright_version: PLAYWRIGHT_VERSION,
  three_version: THREE_VERSION,
  chromium_executable: execPath,
  chromium_version: version,
  ensured_at: new Date().toISOString(),
};
writeFileSync(join(outDir, "chromium.json"), JSON.stringify(meta, null, 2) + "\n");
console.log(JSON.stringify({ ok: true, ...meta }, null, 2));
