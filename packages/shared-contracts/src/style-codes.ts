export const STYLE_CODES = ["modern_minimal", "warm_wood", "light_luxury"] as const;

export type StyleCode = (typeof STYLE_CODES)[number];

export const STYLE_DISPLAY_GROUPS: Record<StyleCode, "bright" | "warm" | "premium"> = {
  modern_minimal: "bright",
  warm_wood: "warm",
  light_luxury: "premium",
};
