/** Frozen dependency pins for RENDER-001 candidate B. */
export const THREE_VERSION = "0.185.1";
// Security-maintenance pin after the completed RENDER-001 evaluation. Historical
// evidence continues to identify Playwright 1.52.0 / Chromium build 1169.
export const PLAYWRIGHT_VERSION = "1.55.1";
/** Playwright Chromium build id for playwright@1.55.1. */
export const CHROMIUM_BUILD_ID = "1193";
export const ADAPTER_ID = "three";
export const DRIVER_VERSION = "three-driver-v3-playwright-security-refresh";

/** Chromium launch flags frozen for spike determinism. */
export const CHROMIUM_ARGS = Object.freeze([
  "--enable-webgl",
  "--enable-webgl2",
  "--ignore-gpu-blocklist",
  "--disable-dev-shm-usage",
  "--use-angle=metal",
  "--disable-background-networking",
  "--disable-extensions",
  "--disable-sync",
  "--metrics-recording-only",
  "--no-first-run",
  "--host-resolver-rules=MAP * 0.0.0.0, EXCLUDE 127.0.0.1, EXCLUDE localhost",
]);
