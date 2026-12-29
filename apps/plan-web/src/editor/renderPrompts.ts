export interface QuickPromptChip {
  id: string;
  label: string;
  prompt: string;
}

/** 首图生成：光影时段（单选，再次点击可取消）。 */
export const LIGHTING_PROMPTS: readonly QuickPromptChip[] = [
  { id: "daylight", label: "自然日光", prompt: "柔和自然日光采光，通透明亮" },
  { id: "sunset", label: "暖阳午后", prompt: "午后斜射暖阳，柔长光影层次" },
  { id: "night", label: "温馨夜灯", prompt: "傍晚温馨暖色灯光，线性灯带与台灯点亮" },
];

/** 首图生成：材质与软装氛围（可多选叠加）。 */
export const DETAIL_PROMPTS: readonly QuickPromptChip[] = [
  { id: "no-main-light", label: "无主灯设计", prompt: "无主灯设计，磁吸轨道灯与隐藏灯带" },
  { id: "light-wood", label: "浅原木地板", prompt: "浅原木色木地板通铺，温润自然" },
  { id: "cream-wall", label: "奶白柔光墙", prompt: "低饱和奶白色哑光墙面" },
  { id: "linen-curtain", label: "棉麻纱帘", prompt: "米白纱帘配浅咖棉麻布帘，柔和透光" },
  { id: "plants", label: "绿植点缀", prompt: "角落点缀室内绿植，增添生机" },
];

/** 成片微调：高频局部调整快捷词（可多选叠加）。 */
export const REFINE_PROMPTS: readonly QuickPromptChip[] = [
  { id: "warmer-light", label: "灯光调暖更温馨", prompt: "将整体灯光调暖，增强柔和光影层次" },
  { id: "sheer-curtain", label: "换米白纱帘", prompt: "把窗帘换成米白色透光纱帘" },
  { id: "cream-walls", label: "墙面改奶白色", prompt: "将墙面颜色调整为柔和奶白色" },
  { id: "more-daylight", label: "增强自然采光", prompt: "增强窗外自然日光洒入效果，画面更通透" },
  { id: "add-decor", label: "增加绿植与挂画", prompt: "在空白角落与墙面适当增加绿植和简约装饰画" },
  { id: "wood-floor", label: "地板换浅原木色", prompt: "把地面材质更换为浅原木色地板" },
];

export interface ComposeRenderPromptInput {
  isRefinement: boolean;
  lightingId: string | null;
  detailIds: readonly string[];
  refineIds: readonly string[];
  manualText: string;
}

/** 将已选快捷提示词与手动输入合成为最终发给后端的 user_prompt（去重、限 500 字内）。 */
export function composeRenderPrompt(input: ComposeRenderPromptInput): string {
  const parts: string[] = [];
  if (input.isRefinement) {
    const selected = new Set(input.refineIds);
    for (const chip of REFINE_PROMPTS) {
      if (selected.has(chip.id)) parts.push(chip.prompt);
    }
  } else {
    if (input.lightingId) {
      const lighting = LIGHTING_PROMPTS.find((chip) => chip.id === input.lightingId);
      if (lighting) parts.push(lighting.prompt);
    }
    const selected = new Set(input.detailIds);
    for (const chip of DETAIL_PROMPTS) {
      if (selected.has(chip.id)) parts.push(chip.prompt);
    }
  }

  const trimmedManual = input.manualText.trim();
  if (trimmedManual) parts.push(trimmedManual);

  return parts.join("；").slice(0, 500);
}

/** 生成对话气泡展示用的简洁摘要（优先用短标签，避免把长提示词铺满气泡）。 */
export function summarizePromptSelection(input: ComposeRenderPromptInput): string {
  const labels: string[] = [];
  if (input.isRefinement) {
    const selected = new Set(input.refineIds);
    for (const chip of REFINE_PROMPTS) {
      if (selected.has(chip.id)) labels.push(chip.label);
    }
  } else {
    if (input.lightingId) {
      const lighting = LIGHTING_PROMPTS.find((chip) => chip.id === input.lightingId);
      if (lighting) labels.push(lighting.label);
    }
    const selected = new Set(input.detailIds);
    for (const chip of DETAIL_PROMPTS) {
      if (selected.has(chip.id)) labels.push(chip.label);
    }
  }

  const trimmedManual = input.manualText.trim();
  if (trimmedManual) labels.push(trimmedManual);
  return labels.join("、");
}
