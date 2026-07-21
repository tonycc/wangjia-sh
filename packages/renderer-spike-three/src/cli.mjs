#!/usr/bin/env node
import { preflightInfo, renderJob } from "./render.mjs";

async function main(argv) {
  process.env.RENDER_SPIKE_OFFLINE = process.env.RENDER_SPIKE_OFFLINE || "1";
  const cmd = argv[0] || "render";
  if (cmd === "preflight") {
    const info = await preflightInfo();
    console.log(JSON.stringify(info, null, 2));
    process.exit(info.ok ? 0 : 2);
  }
  if (cmd === "render") {
    const args = Object.fromEntries(
      argv.slice(1).reduce((acc, cur, idx, arr) => {
        if (cur.startsWith("--") && idx + 1 < arr.length) {
          acc.push([cur.slice(2), arr[idx + 1]]);
        }
        return acc;
      }, []),
    );
    if (!args.job || !args.out) {
      console.error("usage: node src/cli.mjs render --job <job.json> --out <dir> [--timeout-ms N]");
      process.exit(2);
    }
    const meta = await renderJob({
      jobPath: args.job,
      outputDir: args.out,
      timeoutMs: Number(args["timeout-ms"] || 180000),
    });
    console.log(JSON.stringify({ ok: true, meta }, null, 2));
    return;
  }
  console.error(`unknown command: ${cmd}`);
  process.exit(2);
}

main(process.argv.slice(2)).catch((err) => {
  console.error(String(err && err.stack ? err.stack : err));
  process.exit(1);
});
