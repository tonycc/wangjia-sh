export interface QuickPromptChip {
  id: string;
  label: string;
  prompt: string;
}

/** 首图生成：光影时段（单选，点击自动填入/替换输入框内容，再次点击移除）。 */
export const LIGHTING_PROMPTS: readonly QuickPromptChip[] = [
  { id: "daylight", label: "自然日光", prompt: "柔和自然日光采光，通透明亮" },
  { id: "sunset", label: "暖阳午后", prompt: "午后斜射暖阳，柔长光影层次" },
  { id: "night", label: "温馨夜灯", prompt: "傍晚温馨暖色灯光，线性灯带与台灯点亮" },
];

/** 首图生成：材质与软装氛围（可多选，点击自动填入/移除输入框内容）。 */
export const DETAIL_PROMPTS: readonly QuickPromptChip[] = [
  { id: "no-main-light", label: "无主灯设计", prompt: "无主灯设计，磁吸轨道灯与隐藏灯带" },
  { id: "light-wood", label: "浅原木地板", prompt: "浅原木色木地板通铺，温润自然" },
  { id: "cream-wall", label: "奶白柔光墙", prompt: "低饱和奶白色哑光墙面" },
  { id: "linen-curtain", label: "棉麻纱帘", prompt: "米白纱帘配浅咖棉麻布帘，柔和透光" },
  { id: "plants", label: "绿植点缀", prompt: "角落点缀室内绿植，增添生机" },
];

/** 成片微调：高频局部调整快捷词（可多选，点击自动填入/移除输入框内容）。 */
export const REFINE_PROMPTS: readonly QuickPromptChip[] = [
  { id: "warmer-light", label: "灯光调暖更温馨", prompt: "将整体灯光调暖，增强柔和光影层次" },
  { id: "sheer-curtain", label: "换米白纱帘", prompt: "把窗帘换成米白色透光纱帘" },
  { id: "cream-walls", label: "墙面改奶白色", prompt: "将墙面颜色调整为柔和奶白色" },
  { id: "more-daylight", label: "增强自然采光", prompt: "增强窗外自然日光洒入效果，画面更通透" },
  { id: "add-decor", label: "增加绿植与挂画", prompt: "在空白角落与墙面适当增加绿植和简约装饰画" },
  { id: "wood-floor", label: "地板换浅原木色", prompt: "把地面材质更换为浅原木色地板" },
];

const MAX_PROMPT_LENGTH = 500;

function splitSegments(text: string): string[] {
  return text
    .split(/[；;]+/)
    .map((part) => part.trim())
    .filter(Boolean);
}

/** 判断某条快捷提示词当前是否已填入输入框。 */
export function hasPromptChip(draft: string, chip: QuickPromptChip): boolean {
  return splitSegments(draft).includes(chip.prompt);
}

/** 切换多选快捷提示词：未选中则追加到输入框，已选中则从输入框移除。 */
export function togglePromptInDraft(draft: string, chip: QuickPromptChip): string {
  const segments = splitSegments(draft);
  const idx = segments.indexOf(chip.prompt);
  if (idx >= 0) {
    segments.splice(idx, 1);
    return segments.join("；");
  }
  const next = [...segments, chip.prompt].join("；");
  return next.slice(0, MAX_PROMPT_LENGTH);
}

/** 切换互斥分组（如光影时段）快捷提示词：已选中则移除，未选中则替换同组其余词并填入。 */
export function toggleExclusivePromptInDraft(
  draft: string,
  chip: QuickPromptChip,
  group: readonly QuickPromptChip[],
): string {
  const segments = splitSegments(draft);
  const alreadySelected = segments.includes(chip.prompt);
  const groupPrompts = new Set(group.map((item) => item.prompt));
  const rest = segments.filter((part) => !groupPrompts.has(part));
  if (alreadySelected) {
    return rest.join("；");
  }
  const next = [chip.prompt, ...rest].join("；");
  return next.slice(0, MAX_PROMPT_LENGTH);
}
