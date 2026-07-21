/** Frozen dependency pins for RENDER-001 candidate B. */
export const THREE_VERSION = "0.185.1";
export const PLAYWRIGHT_VERSION = "1.52.0";
/** Playwright Chromium build id for playwright@1.52.0 (recorded at install). */
export const CHROMIUM_BUILD_ID = "1169";
export const ADAPTER_ID = "three";
export const DRIVER_VERSION = "three-driver-v2-furniture-authority";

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
