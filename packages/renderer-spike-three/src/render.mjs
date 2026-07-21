import { createServer } from "node:http";
import { readFileSync, writeFileSync, mkdirSync, existsSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join, extname } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import {
  ADAPTER_ID,
  CHROMIUM_ARGS,
  DRIVER_VERSION,
  PLAYWRIGHT_VERSION,
  THREE_VERSION,
} from "./pinned.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const pkgRoot = join(here, "..");
const publicDir = join(pkgRoot, "public");
const require = createRequire(import.meta.url);
// three package exports block ./package.json; resolve entry then climb to root.
const threeRoot = join(dirname(require.resolve("three")), "..");

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".glb": "model/gltf-binary",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
};

function assertOfflineMode() {
  if (process.env.RENDER_SPIKE_OFFLINE !== "1") {
    throw new Error("RENDER_SPIKE_OFFLINE=1 is required for Three spike driver");
  }
}

function isLoopbackUrl(rawUrl) {
  const url = new URL(rawUrl);
  return ["127.0.0.1", "localhost", "::1", "[::1]"].includes(url.hostname);
}

function b64ToBuf(b64) {
  return Buffer.from(b64, "base64");
}

function startJobServer(jobPath, assetMap) {
  const jobRaw = readFileSync(jobPath);
  const server = createServer((req, res) => {
    const url = new URL(req.url || "/", "http://127.0.0.1");
    let filePath = null;
    if (url.pathname === "/job.json") {
      res.writeHead(200, { "content-type": MIME[".json"] });
      res.end(jobRaw);
      return;
    }
    if (url.pathname === "/assets/preview.glb") {
      filePath = assetMap.preview_glb;
    } else if (url.pathname.startsWith("/pbr/")) {
      const parts = url.pathname.slice("/pbr/".length).split("/");
      const kind = decodeURIComponent(parts[0] || "");
      const mapKey = decodeURIComponent(parts[1] || "basecolor");
      const entry = assetMap.pbr_maps_by_kind?.[kind]?.[mapKey];
      filePath = entry?.path || assetMap.pbr_basecolor_by_kind?.[kind] || null;
    } else if (url.pathname.startsWith("/lod/")) {
      const filename = decodeURIComponent(url.pathname.slice("/lod/".length));
      filePath = assetMap.lod_by_file?.[filename] || null;
    } else if (url.pathname.startsWith("/vendor/addons/")) {
      const rel = url.pathname.slice("/vendor/addons/".length);
      filePath = join(threeRoot, "examples", "jsm", rel);
    } else if (url.pathname.startsWith("/vendor/")) {
      // three.module.js also pulls three.core.js from the same build/ folder
      const rel = url.pathname.slice("/vendor/".length);
      filePath = join(threeRoot, "build", rel);
    } else if (url.pathname === "/" || url.pathname === "/index.html") {
      filePath = join(publicDir, "index.html");
    } else if (url.pathname === "/app.js") {
      filePath = join(publicDir, "app.js");
    }

    if (!filePath || !existsSync(filePath)) {
      console.error("404", url.pathname, "->", filePath);
      res.writeHead(404);
      res.end("not found");
      return;
    }
    const ext = extname(filePath).toLowerCase();
    res.writeHead(200, { "content-type": MIME[ext] || "application/octet-stream" });
    res.end(readFileSync(filePath));
  });

  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address();
      resolve({ server, baseUrl: `http://127.0.0.1:${port}` });
    });
  });
}

export async function preflightInfo() {
  assertOfflineMode();
  const execPath = chromium.executablePath();
  if (!existsSync(execPath)) {
    throw new Error(
      `Chromium not installed at ${execPath}; run npm run ensure-browser`,
    );
  }
  const browser = await chromium.launch({
    headless: true,
    args: [...CHROMIUM_ARGS],
  });
  try {
    const version = browser.version();
    const page = await browser.newPage();
    await page.setContent("<canvas id=c></canvas>");
    const webgl2 = await page.evaluate(() => {
      const c = document.getElementById("c");
      const gl = c.getContext("webgl2");
      if (!gl) return { ok: false };
      return {
        ok: true,
        vendor: gl.getParameter(gl.VENDOR),
        renderer: gl.getParameter(gl.RENDERER),
      };
    });
    return {
      ok: Boolean(webgl2.ok),
      candidate_id: ADAPTER_ID,
      driver_version: DRIVER_VERSION,
      three_version: THREE_VERSION,
      playwright_version: PLAYWRIGHT_VERSION,
      chromium_version: version,
      chromium_executable: execPath,
      webgl2,
    };
  } finally {
    await browser.close();
  }
}

export async function renderJob({ jobPath, outputDir, timeoutMs = 180_000 }) {
  assertOfflineMode();
  const job = JSON.parse(readFileSync(jobPath, "utf8"));
  mkdirSync(outputDir, { recursive: true });
  const assetMap = {
    preview_glb: job.preview_glb,
    pbr_basecolor_by_kind: job.pbr_basecolor_by_kind || {},
    pbr_maps_by_kind: job.pbr_maps_by_kind || {},
    lod_by_file: Object.fromEntries(
      (job.instances || [])
        .filter((row) => row.asset_path && row.asset_url)
        .map((row) => [String(row.asset_url).split("/").pop(), row.asset_path]),
    ),
  };
  if (!existsSync(assetMap.preview_glb)) {
    throw new Error(`preview glb missing: ${assetMap.preview_glb}`);
  }

  const { server, baseUrl } = await startJobServer(jobPath, assetMap);
  const browser = await chromium.launch({
    headless: true,
    args: [...CHROMIUM_ARGS],
  });
  const started = Date.now();
  try {
    const page = await browser.newPage({
      viewport: {
        width: job.camera.width_px,
        height: job.camera.height_px,
        deviceScaleFactor: 1,
      },
    });
    await page.route("**/*", async (route) => {
      if (isLoopbackUrl(route.request().url())) {
        await route.continue();
      } else {
        await route.abort("blockedbyclient");
      }
    });
    page.on("pageerror", (err) => {
      console.error("pageerror", err);
    });
    page.on("console", (msg) => {
      if (msg.type() === "error") console.error("console", msg.text());
    });

    await page.goto(baseUrl + "/", { waitUntil: "domcontentloaded", timeout: timeoutMs });
    await page.waitForFunction(
      () => document.title === "SPIKE_DONE" || document.title === "SPIKE_FAIL",
      null,
      { timeout: timeoutMs },
    );
    const result = await page.evaluate(() => window.__SPIKE_RESULT__);
    if (!result || !result.ok) {
      throw new Error(result?.error || "three spike render failed");
    }

    const files = {};
    for (const [name, b64] of Object.entries(result.files)) {
      const buf = b64ToBuf(b64);
      const dest = join(outputDir, name);
      writeFileSync(dest, buf);
      files[name] = dest;
    }

    const meta = {
      ok: true,
      candidate_id: ADAPTER_ID,
      driver_version: DRIVER_VERSION,
      three_version: THREE_VERSION,
      playwright_version: PLAYWRIGHT_VERSION,
      chromium_version: browser.version(),
      webgl: {
        vendor: result.vendor,
        renderer: result.renderer,
      },
      tag_debug: result.tag_debug || null,
      lod_stats: result.lod_stats || null,
      timings_ms: result.timings_ms,
      width_px: result.width_px,
      height_px: result.height_px,
      duration_ms: Date.now() - started,
      files,
    };
    writeFileSync(join(outputDir, "driver_meta.json"), JSON.stringify(meta, null, 2) + "\n");
    return meta;
  } finally {
    await browser.close();
    await new Promise((resolve) => server.close(resolve));
  }
}
