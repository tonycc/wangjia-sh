import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { basename, dirname, extname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const scriptPath = fileURLToPath(import.meta.url);
const defaultRoot = resolve(dirname(scriptPath), "..");
const defaultAllowlist = resolve(defaultRoot, "scripts/ai-render-retired-path-allowlist.json");

const TERM_DEFINITIONS = [
  { id: "retired_layout_import", pattern: "(?:from|import)\\s+app\\.domains\\.(?:scene_compiler|scenes\\.(?:builder|builder_v2|freezing)|rendering\\.(?:furniture_layout|cp_sat_layout|placement_rules|binding_preparation)|floorplans\\.wall_editing)\\b", flags: "", sourcePattern: "^apps/api/(?:app/|scripts/)" },
  { id: "retired_floorplan_editor", pattern: "(?:structure-snapshots/[^\\s\"\\x27`]+/(?:layout|wall-edits|wall-edit-capabilities|render-bindings/prepare)|preview-artifact|pkg-design/(?:floorplan-confirm|layout-confirm|render-space)/|lib/(?:floorplan|gltf|render-space)/)", flags: "", sourcePattern: "^(?:miniprogram/|apps/admin-web/src/|apps/plan-web/src/|packages/plan-editor-vue/src/|packages/api-client/(?:src/|openapi\\.json))" },
  { id: "liblib", pattern: "\\bliblib(?:ai|_ultra)?\\b", flags: "i" },
  { id: "legacy_refiner_config", pattern: "\\brender_refiner_model_name\\b", flags: "i" },
  { id: "legacy_refiner_method", pattern: "\\b_maybe_refine\\b", flags: "i" },
  { id: "single_control_image", pattern: "\\bcontrol_image_bytes\\b", flags: "i" },
  { id: "legacy_asset_variant", pattern: "\\bai_enhanced\\b", flags: "i" },
  { id: "legacy_openai_images", pattern: "\\bopenai_images\\b", flags: "i" },
  { id: "blender", pattern: "\\bblender\\b", flags: "i" },
  {
    id: "pbr_pipeline",
    pattern: "\\b(?:pbr_pipeline|pbr_renderer|pbr_render_job|render_variant_pbr)\\b",
    flags: "i",
  },
  {
    id: "render_shadow_pipeline",
    pattern: "\\b(?:dual_pipeline|render_shadow|shadow_render|shadow_pipeline)\\b",
    flags: "i",
  },
  { id: "pbr", pattern: "\\bpbr\\b", flags: "i" },
  { id: "shadow", pattern: "\\bshadow\\b", flags: "i" },
  { id: "wireframe", pattern: "\\bwireframe\\b", flags: "i" },
  {
    id: "secret_material",
    pattern:
      "(?:-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\\bgh[pousr]_[A-Za-z0-9]{30,}\\b|\\bAKIA[0-9A-Z]{16}\\b|\\bAKID[A-Za-z0-9]{20,}\\b|\\bsk-[A-Za-z0-9_-]{32,}\\b)",
    flags: "",
  },
];

const TEXT_EXTENSIONS = new Set([
  ".cfg",
  ".conf",
  ".css",
  ".env",
  ".example",
  ".html",
  ".ini",
  ".js",
  ".json",
  ".lock",
  ".md",
  ".mjs",
  ".py",
  ".sh",
  ".sql",
  ".toml",
  ".ts",
  ".tsx",
  ".txt",
  ".vue",
  ".wxml",
  ".wxss",
  ".yaml",
  ".yml",
]);

function parseArgs(argv) {
  const options = {
    allowlist: defaultAllowlist,
    filesFrom: "",
    root: defaultRoot,
  };

  for (let index = 0; index < argv.length; index += 1) {
    const flag = argv[index];
    const value = argv[index + 1];
    if (flag === "--root" && value) {
      options.root = resolve(value);
      index += 1;
    } else if (flag === "--allowlist" && value) {
      options.allowlist = resolve(value);
      index += 1;
    } else if (flag === "--files-from" && value) {
      options.filesFrom = resolve(value);
      index += 1;
    } else {
      throw new Error(`unknown or incomplete argument: ${flag}`);
    }
  }

  return options;
}

function readTrackedFiles(root, filesFrom) {
  if (filesFrom) {
    return readFileSync(filesFrom, "utf8")
      .split(/\r?\n/)
      .map((value) => value.trim())
      .filter(Boolean);
  }

  const tracked = execFileSync("git", ["ls-files", "-z"], {
    cwd: root,
    encoding: "utf8",
  });
  // 同时扫描未跟踪文件（--others --exclude-standard）：.npmrc 等新凭据文件在首次提交前
  // 也必须通过 secret_material / npmrc_plaintext_token 检查，防止明文 Token 进入 Git 历史。
  const untracked = execFileSync(
    "git",
    ["ls-files", "--others", "--exclude-standard", "-z"],
    { cwd: root, encoding: "utf8" },
  );
  const files = [
    ...new Set([...tracked.split("\0"), ...untracked.split("\0")].filter(Boolean)),
  ];

  for (const localFile of [
    "scripts/check-ai-render-retired-paths.mjs",
    "scripts/ai-render-retired-path-allowlist.json",
  ]) {
    if (existsSync(resolve(root, localFile)) && !files.includes(localFile)) {
      files.push(localFile);
    }
  }
  return files;
}

function isTextFile(path) {
  const name = basename(path);
  return (
    TEXT_EXTENSIONS.has(extname(path).toLowerCase()) ||
    name === ".npmrc" ||
    name === "Dockerfile" ||
    name.startsWith("Dockerfile.")
  );
}

// .npmrc 中的认证行只允许使用环境变量占位符，禁止明文 Token。
const NPMRC_AUTH_LINE = /_authToken\s*=\s*(\S+)/;
const NPMRC_TOKEN_PLACEHOLDER = /^\$\{[A-Z0-9_]+\}$/;

function scanNpmrcCredentials(file, lines) {
  const failures = [];
  if (basename(file) !== ".npmrc") {
    return failures;
  }
  for (let index = 0; index < lines.length; index += 1) {
    const match = NPMRC_AUTH_LINE.exec(lines[index]);
    if (match && !NPMRC_TOKEN_PLACEHOLDER.test(match[1])) {
      failures.push({
        file,
        line: index + 1,
        term: "npmrc_plaintext_token",
      });
    }
  }
  return failures;
}

function loadAllowlist(path) {
  const parsed = JSON.parse(readFileSync(path, "utf8"));
  if (parsed.schema_version !== 1 || !Array.isArray(parsed.rules)) {
    throw new Error("allowlist schema_version or rules is invalid");
  }

  const knownTerms = new Set(TERM_DEFINITIONS.map((definition) => definition.id));
  return parsed.rules.map((rule, index) => {
    if (
      typeof rule.path_pattern !== "string" ||
      !Array.isArray(rule.terms) ||
      rule.terms.length === 0 ||
      typeof rule.reason !== "string" ||
      !rule.reason.trim()
    ) {
      throw new Error(`allowlist rule ${index + 1} is invalid`);
    }
    for (const term of rule.terms) {
      if (term !== "*" && !knownTerms.has(term)) {
        throw new Error(`allowlist rule ${index + 1} has unknown term: ${term}`);
      }
    }
    return {
      ...rule,
      pathRegex: new RegExp(rule.path_pattern),
    };
  });
}

function allowedReason(file, termId, rules) {
  // 真实凭据类命中（secret_material、npmrc_plaintext_token）不允许被任何规则豁免，
  // 即使规则使用 terms: ["*"]。
  if (termId === "secret_material" || termId === "npmrc_plaintext_token") {
    return "";
  }
  const rule = rules.find(
    (candidate) =>
      candidate.pathRegex.test(file) &&
      (candidate.terms.includes("*") || candidate.terms.includes(termId)),
  );
  return rule?.reason ?? "";
}

function scanFile(root, file, rules) {
  const fullPath = resolve(root, file);
  if (!existsSync(fullPath) || !isTextFile(file)) {
    return [];
  }

  const lines = readFileSync(fullPath, "utf8").split(/\r?\n/);
  const failures = scanNpmrcCredentials(file, lines);
  for (const definition of TERM_DEFINITIONS) {
    if (definition.sourcePattern && !new RegExp(definition.sourcePattern).test(file)) continue;
    const regex = new RegExp(definition.pattern, definition.flags);
    for (let index = 0; index < lines.length; index += 1) {
      if (!regex.test(lines[index])) {
        continue;
      }
      if (!allowedReason(file, definition.id, rules)) {
        failures.push({
          file,
          line: index + 1,
          term: definition.id,
        });
      }
    }
  }
  return failures;
}

function main() {
  const options = parseArgs(process.argv.slice(2));
  const rules = loadAllowlist(options.allowlist);
  const files = readTrackedFiles(options.root, options.filesFrom);
  const failures = files.flatMap((file) => scanFile(options.root, file, rules));

  if (failures.length > 0) {
    process.stderr.write("AI render retired-path scan failed:\n");
    for (const failure of failures) {
      process.stderr.write(
        `- ${failure.file}:${failure.line} [${failure.term}] is not allowlisted\n`,
      );
    }
    process.exitCode = 1;
    return;
  }

  process.stdout.write(
    `AI render retired-path scan passed (${files.length} tracked files, ${rules.length} allowlist rules).\n`,
  );
}

main();
