import { describe, expect, it } from "vitest";
import {
  DETAIL_PROMPTS,
  LIGHTING_PROMPTS,
  REFINE_PROMPTS,
  hasPromptChip,
  toggleExclusivePromptInDraft,
  togglePromptInDraft,
} from "./renderPrompts";

describe("renderPrompts", () => {
  it("appends and removes multi-select detail chips inside the draft while preserving manual text", () => {
    const noMainLight = DETAIL_PROMPTS.find((c) => c.id === "no-main-light")!;
    const plants = DETAIL_PROMPTS.find((c) => c.id === "plants")!;

    let draft = "沙发用浅米色布艺";
    draft = togglePromptInDraft(draft, noMainLight);
    expect(hasPromptChip(draft, noMainLight)).toBe(true);
    expect(draft).toBe(`沙发用浅米色布艺；${noMainLight.prompt}`);

    draft = togglePromptInDraft(draft, plants);
    expect(hasPromptChip(draft, plants)).toBe(true);

    // 再次点击移除，保留其余已选词与手动输入
    draft = togglePromptInDraft(draft, noMainLight);
    expect(hasPromptChip(draft, noMainLight)).toBe(false);
    expect(draft).toBe(`沙发用浅米色布艺；${plants.prompt}`);
  });

  it("replaces previous lighting chip when selecting another exclusive lighting chip", () => {
    const daylight = LIGHTING_PROMPTS.find((c) => c.id === "daylight")!;
    const night = LIGHTING_PROMPTS.find((c) => c.id === "night")!;
    const plants = DETAIL_PROMPTS.find((c) => c.id === "plants")!;

    let draft = togglePromptInDraft("", plants);
    draft = toggleExclusivePromptInDraft(draft, daylight, LIGHTING_PROMPTS);
    expect(hasPromptChip(draft, daylight)).toBe(true);
    expect(hasPromptChip(draft, plants)).toBe(true);

    // 切换为温馨夜灯：自动替换自然日光，保留绿植点缀
    draft = toggleExclusivePromptInDraft(draft, night, LIGHTING_PROMPTS);
    expect(hasPromptChip(draft, daylight)).toBe(false);
    expect(hasPromptChip(draft, night)).toBe(true);
    expect(hasPromptChip(draft, plants)).toBe(true);

    // 再次点击温馨夜灯：取消选中
    draft = toggleExclusivePromptInDraft(draft, night, LIGHTING_PROMPTS);
    expect(hasPromptChip(draft, night)).toBe(false);
    expect(draft).toBe(plants.prompt);
  });

  it("toggles refine chips cleanly and respects the 500-char limit", () => {
    const warmer = REFINE_PROMPTS.find((c) => c.id === "warmer-light")!;
    const filled = togglePromptInDraft("", warmer);
    expect(filled).toBe(warmer.prompt);
    expect(hasPromptChip(filled, warmer)).toBe(true);

    const clamped = togglePromptInDraft("a".repeat(495), warmer);
    expect(clamped.length).toBe(500);
  });
});
