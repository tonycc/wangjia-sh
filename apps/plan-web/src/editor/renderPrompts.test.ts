import { describe, expect, it } from "vitest";
import {
  DETAIL_PROMPTS,
  LIGHTING_PROMPTS,
  REFINE_PROMPTS,
  composeRenderPrompt,
  summarizePromptSelection,
} from "./renderPrompts";

describe("renderPrompts", () => {
  it("composes lighting, detail chips, and manual text for new renders", () => {
    const prompt = composeRenderPrompt({
      isRefinement: false,
      lightingId: "sunset",
      detailIds: ["plants", "no-main-light"],
      refineIds: ["warmer-light"],
      manualText: "  沙发用浅米色布艺  ",
    });

    expect(prompt).toBe(
      [
        LIGHTING_PROMPTS.find((c) => c.id === "sunset")!.prompt,
        DETAIL_PROMPTS.find((c) => c.id === "no-main-light")!.prompt,
        DETAIL_PROMPTS.find((c) => c.id === "plants")!.prompt,
        "沙发用浅米色布艺",
      ].join("；"),
    );
  });

  it("uses only refine chips and manual text in refinement mode", () => {
    const prompt = composeRenderPrompt({
      isRefinement: true,
      lightingId: "night",
      detailIds: ["cream-wall"],
      refineIds: ["sheer-curtain", "warmer-light"],
      manualText: "再柔和一点",
    });

    expect(prompt).toBe(
      [
        REFINE_PROMPTS.find((c) => c.id === "warmer-light")!.prompt,
        REFINE_PROMPTS.find((c) => c.id === "sheer-curtain")!.prompt,
        "再柔和一点",
      ].join("；"),
    );
  });

  it("summarizes selected chips by short labels and enforces the 500-char limit", () => {
    const summary = summarizePromptSelection({
      isRefinement: false,
      lightingId: "daylight",
      detailIds: ["light-wood", "linen-curtain"],
      refineIds: [],
      manualText: "偏暖色调",
    });
    expect(summary).toBe("自然日光、浅原木地板、棉麻纱帘、偏暖色调");

    const clamped = composeRenderPrompt({
      isRefinement: false,
      lightingId: "daylight",
      detailIds: [],
      refineIds: [],
      manualText: "a".repeat(600),
    });
    expect(clamped.length).toBe(500);
  });
});
