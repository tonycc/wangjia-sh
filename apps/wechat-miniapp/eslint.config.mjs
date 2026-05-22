import js from "@eslint/js";
import { fileURLToPath } from "node:url";
import path from "node:path";
import tseslint from "typescript-eslint";

const dirname = path.dirname(fileURLToPath(import.meta.url));

export default [
  {
    ignores: ["node_modules", "dist", "miniprogram/miniprogram_npm"],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ["miniprogram/**/*.ts"],
    languageOptions: {
      parserOptions: {
        projectService: true,
        tsconfigRootDir: dirname,
      },
      globals: {
        App: "readonly",
        Page: "readonly",
        getApp: "readonly",
        wx: "readonly",
      },
    },
  },
];
