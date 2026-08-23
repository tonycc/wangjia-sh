// 平台内置的 3 个默认风格 code（seed 顺序）。风格 code 已放开为自由字符串，
// 新增自定义风格不再收敛为固定枚举，故不再与 OpenAPI 做枚举漂移校验。
export const DEFAULT_STYLE_CODES = ["modern_minimal", "warm_wood", "light_luxury"] as const;

export type DefaultStyleCode = (typeof DEFAULT_STYLE_CODES)[number];

// 风格 code 为自由字符串（^[a-z][a-z0-9_]{1,63}$），由后端在创建时校验。
export type StyleCode = string;

export const STYLE_DISPLAY_GROUPS: Record<DefaultStyleCode, "bright" | "warm" | "premium"> = {
  modern_minimal: "bright",
  warm_wood: "warm",
  light_luxury: "premium",
};
