/** 模拟平台接口：数据存在浏览器本地，按原型控制条的场景返回异常。 */
import { clone, importStructure } from "@tonycc/plan-editor";
import { layoutPlan, openDraft, type PlanDocument, type PlanDraft } from "./draft";
import { newId } from "./id";
import { SPECS, mirror, toSnapshot, type SpecKey, type StructureSnapshot } from "./plans";

export type Scenario =
  | "normal"
  | "render_quota_empty"
  | "render_fail"
  | "render_timeout"
  | "render_blank"
  | "search_limit"
  | "import_limit"
  | "busy"
  | "session"
  | "conflict"
  | "save_fail";

export interface StyleTemplateItem {
  id: string;
  name: string;
  swatch: string;
  accent: string;
  /** 模拟写实化色调参数（原型展示用） */
  filter: string;
  tint: string;
}

export const STYLE_TEMPLATES: StyleTemplateItem[] = [
  { id: "modern-minimal", name: "现代极简", swatch: "#dfd8cd", accent: "#7b7368", filter: "contrast(1.12) saturate(0.95) brightness(1.04)", tint: "rgba(246, 241, 233, 0.14)" },
  { id: "cream-french", name: "法式奶油", swatch: "#f3e8d8", accent: "#c79e72", filter: "contrast(1.06) saturate(1.08) sepia(0.14) brightness(1.06)", tint: "rgba(255, 236, 208, 0.2)" },
  { id: "midcentury-wood", name: "中古暖木", swatch: "#b87c4b", accent: "#7a4424", filter: "contrast(1.16) saturate(1.22) sepia(0.22) brightness(0.98)", tint: "rgba(184, 108, 48, 0.16)" },
  { id: "wabi-wood", name: "原木侘寂", swatch: "#d4c3aa", accent: "#8d7458", filter: "contrast(1.08) saturate(0.88) sepia(0.18) brightness(1.02)", tint: "rgba(218, 200, 174, 0.18)" },
  { id: "italian-luxury", name: "意式轻奢", swatch: "#5a534c", accent: "#b8905c", filter: "contrast(1.2) saturate(1.05) brightness(0.96)", tint: "rgba(58, 48, 38, 0.14)" },
];

export const DAILY_RENDER_QUOTA = 5;

export interface RenderJobRecord {
  id: string;
  planId: string;
  roomId: string;
  roomName: string;
  focalLabel: string;
  styleId: string;
  styleName: string;
  /** 若由上一张效果图通过对话微调产生，记录父任务 ID 与版本号。 */
  parentJobId: string | null;
  rootJobId: string;
  version: number;
  userPrompt: string;
  aiSummary: string;
  status: "SUCCEEDED" | "FAILED";
  baseImageUrl: string;
  resultImageUrl: string | null;
  clayCategories: string[];
  failureReason: string | null;
  quotaRefunded: boolean;
  width: number;
  height: number;
  createdAt: number;
}

export interface ConsultLeadRecord {
  id: string;
  planId: string;
  planName: string;
  renderJobId: string | null;
  styleName: string | null;
  phone: string;
  contactName: string;
  city: string;
  note: string;
  createdAt: number;
}

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

export interface Community {
  id: string;
  city: string;
  region: string;
  name: string;
}
export interface FloorPlan {
  id: string;
  communityId: string;
  community: string;
  city: string;
  name: string;
  layout: string;
  area: number;
  spec: SpecKey;
  mirrored: boolean;
}
export interface SavedPlan {
  id: string;
  planId: string;
  name: string;
  document: PlanDocument;
  version: number;
  updatedAt: number;
}

export const PROVINCES: { name: string; cities: string[] }[] = [
  { name: "直辖市", cities: ["北京", "上海", "天津", "重庆"] },
  { name: "广东", cities: ["深圳", "广州", "东莞", "佛山", "珠海", "惠州"] },
  { name: "浙江", cities: ["杭州", "宁波", "温州", "嘉兴"] },
  { name: "江苏", cities: ["南京", "苏州", "无锡", "常州"] },
  { name: "四川", cities: ["成都", "绵阳"] },
  { name: "湖北", cities: ["武汉", "宜昌"] },
];

const COMMUNITIES: Community[] = [
  { id: "sz-sunshine", city: "深圳", region: "南山区", name: "阳光花园" },
  { id: "sz-sunshine-n", city: "深圳", region: "龙华区", name: "阳光花园北区" },
  { id: "sz-starlight", city: "深圳", region: "福田区", name: "星光小区" },
  { id: "gz-sunshine", city: "广州", region: "天河区", name: "阳光里" },
  { id: "sh-green", city: "上海", region: "闵行区", name: "青禾雅苑" },
  { id: "sh-star", city: "上海", region: "浦东新区", name: "星河湾畔" },
];

const UNITS: [string, string, SpecKey, boolean][] = [
  ["sz-sunshine", "A2", "three", false], ["sz-sunshine", "A3", "three", true], ["sz-sunshine", "B1", "threePlus", false],
  ["sz-sunshine", "B2", "threePlus", true], ["sz-sunshine", "C1", "two", false], ["sz-sunshine", "D1", "four", false],
  ["sz-sunshine-n", "1", "two", true], ["sz-sunshine-n", "2", "three", true],
  ["sz-starlight", "01", "one", false], ["sz-starlight", "02", "two", false], ["sz-starlight", "03", "one", true],
  ["gz-sunshine", "甲", "three", false], ["gz-sunshine", "乙", "four", true],
  ["sh-green", "A", "two", false], ["sh-green", "B", "three", true], ["sh-green", "C", "threePlus", false],
  ["sh-star", "一", "four", false], ["sh-star", "二", "threePlus", true],
];

export const FLOOR_PLANS: FloorPlan[] = UNITS.map(([communityId, code, spec, mirrored]) => {
  const community = COMMUNITIES.find((item) => item.id === communityId)!;
  return {
    id: `${communityId}-${UNITS.findIndex((unit) => unit[0] === communityId && unit[1] === code)}`,
    communityId,
    community: community.name,
    city: community.city,
    name: `${code} 户型`,
    layout: SPECS[spec].layout,
    area: SPECS[spec].area,
    spec,
    mirrored,
  };
});

export const floorPlan = (id: string) => FLOOR_PLANS.find((plan) => plan.id === id);

const snapshots = new Map<string, StructureSnapshot>();
export function snapshotOf(planId: string): StructureSnapshot {
  let snapshot = snapshots.get(planId);
  if (!snapshot) {
    const plan = floorPlan(planId);
    if (!plan) throw new ApiError(404, "找不到这个户型");
    snapshot = toSnapshot(`structure-${planId}`, plan.mirrored ? mirror(SPECS[plan.spec]) : SPECS[plan.spec]);
    snapshots.set(planId, snapshot);
  }
  return snapshot;
}

const shells = new Map<string, PlanDocument>();
/** 只有墙体和门窗的户型图，用于列表和导入时的画面。 */
export function shellOf(planId: string): PlanDocument {
  let shell = shells.get(planId);
  if (!shell) {
    shell = importStructure(snapshotOf(planId), planId, "").document;
    shells.set(planId, shell);
  }
  return shell;
}

interface Store {
  phone: string | null;
  signedIn: boolean;
  plans: SavedPlan[];
  recent: string[];
  scenario: Scenario;
  quotaDate?: string;
  quotaUsed?: number;
  renderJobs?: RenderJobRecord[];
  leads?: ConsultLeadRecord[];
  /** 用其他手机号登录过的账号。 */
  others?: Record<string, Pick<Store, "plans" | "recent" | "renderJobs" | "leads">>;
}

const KEY = "plan-web-prototype-1";
let memory: string | null = null;

function read(): Store {
  let raw = memory;
  try {
    raw = localStorage.getItem(KEY) ?? raw;
  } catch { /* 本地存储不可用时只存内存 */ }
  return raw ? (JSON.parse(raw) as Store) : { phone: null, signedIn: false, plans: [], recent: [], scenario: "normal" };
}
function write(store: Store) {
  memory = JSON.stringify(store);
  try {
    localStorage.setItem(KEY, memory);
  } catch { /* 同上 */ }
}
function update(change: (store: Store) => void) {
  const store = read();
  change(store);
  write(store);
}

export const getScenario = () => read().scenario;
export const setScenario = (scenario: Scenario) => update((store) => { store.scenario = scenario; });
export const isSignedIn = () => read().signedIn;
export const rawPhone = () => read().phone ?? "";
export const maskedPhone = () => read().phone?.replace(/^(\d{3})\d{4}(\d{4})$/, "$1****$2") ?? "";

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** 会话过期、保存冲突和保存失败只触发一次，随后恢复正常。 */
function takeScenario(scenario: Scenario): boolean {
  if (getScenario() !== scenario) return false;
  setScenario("normal");
  return true;
}

function requireSession() {
  if (takeScenario("session")) update((store) => { store.signedIn = false; });
  if (!isSignedIn()) throw new ApiError(401, "登录已过期");
}

export function resetAll(withPlans: boolean) {
  const now = Date.now();
  write({
    phone: null,
    signedIn: false,
    plans: withPlans ? samplePlans(now) : [],
    recent: [],
    scenario: "normal",
    quotaDate: todayKey(),
    quotaUsed: 0,
    renderJobs: [],
    leads: [],
  });
}
export function exportStoreSnapshot(): string {
  return JSON.stringify(read());
}
export function importStoreSnapshot(raw: string | undefined) {
  if (!raw) return;
  try {
    write(JSON.parse(raw) as Store);
  } catch { /* 忽略无效快照 */ }
}
export function ensureStore() {
  const boot = (window as unknown as { __PROTO_FRAME__?: { store?: string } }).__PROTO_FRAME__;
  if (boot?.store) {
    importStoreSnapshot(boot.store);
    return;
  }
  let exists = memory !== null;
  try {
    exists ||= localStorage.getItem(KEY) !== null;
  } catch { /* 同上 */ }
  if (!exists) resetAll(true);
}

const roomId = (draft: PlanDraft, name: string) => Object.keys(draft.document.rooms).find((id) => draft.document.rooms[id].name === name)!;

/** 首页和「我们的新家」共用的一套布置好的家。 */
export function sampleHome(name = ""): PlanDraft {
  const planId = "sz-sunshine-2";
  const snapshot = snapshotOf(planId);
  const draft = openDraft(snapshot, layoutPlan(snapshot, planId, name));
  const first = (category: string) => Object.keys(draft.document.furniture).find((id) => draft.document.furniture[id].categoryId === category);
  draft.kernel.setRoomWall(roomId(draft, "客餐厅"), "wall-paint-beige");
  draft.kernel.setRoomWall(roomId(draft, "主卧"), "wall-wood-1");
  draft.kernel.replace(first("sofa")!, { categoryId: "sofa", presetId: "style:sofa-corner", width: 2800, depth: 1700, height: 820 });
  const table = first("side-table");
  if (table) draft.kernel.remove(table);
  draft.kernel.add("plant", { x: 7600, y: 3400 }, { width: 700, depth: 700, height: 1580, presetId: "style:plant-large" });
  return draft;
}

function samplePlans(now: number): SavedPlan[] {
  const saved = (planId: string, draft: PlanDraft, age: number): SavedPlan =>
    ({ id: newId(), planId, name: draft.document.name, document: clone(draft.document), version: 1, updatedAt: now - age });
  const make = (planId: string, name: string, age: number, edit: (draft: PlanDraft) => void): SavedPlan => {
    const snapshot = snapshotOf(planId);
    const draft = openDraft(snapshot, layoutPlan(snapshot, planId, name));
    edit(draft);
    return saved(planId, draft, age);
  };
  const hour = 3_600_000;
  return [
    saved("sz-sunshine-2", sampleHome("我们的新家"), 2 * hour),
    make("sz-sunshine-0", "阳光花园 A2 户型", 26 * hour, (draft) => {
      const study = roomId(draft, "书房");
      for (const [id, item] of Object.entries(draft.document.furniture)) {
        if (item.categoryId === "desk" && draft.kernel.roomAt(item) === study) draft.kernel.remove(id);
      }
      draft.kernel.renameRoom(study, "儿童房", "bedroom");
      draft.kernel.setRoomWall(study, "wall-paint-beige");
      draft.kernel.add("kids-bed", { x: 1750, y: 7400 }, { width: 1200, depth: 2000, height: 900, presetId: "kids-bed-1", rotation: 180 });
    }),
    make("sz-starlight-9", "爸妈家", 6 * 24 * hour, (draft) => {
      draft.kernel.renameRoom(roomId(draft, "未命名空间"), "过道", "hallway");
    }),
  ];
}

let failedCodes = 0;
export const DEMO_CODE = "123456";

export async function sendCode(phone: string, purpose: "login" | "close") {
  await wait(400);
  if (purpose === "close" && phone !== read().phone) throw new ApiError(400, "和登录的手机号不一致");
  failedCodes = 0;
}
function checkCode(code: string) {
  if (failedCodes >= 5) throw new ApiError(400, "验证码已失效，请重新获取");
  if (code === DEMO_CODE) return;
  failedCodes += 1;
  throw new ApiError(400, failedCodes >= 5 ? "验证码已失效，请重新获取" : "验证码不正确");
}
export async function login(phone: string, code: string) {
  await wait(500);
  checkCode(code);
  update((store) => {
    // 每个手机号是一个账号，方案各存各的。
    if (store.phone !== phone) {
      const { [phone]: mine, ...others } = store.others ?? {};
      if (store.phone) others[store.phone] = { plans: store.plans, recent: store.recent };
      if (mine || store.phone) Object.assign(store, mine ?? { plans: [], recent: [] });
      store.others = others;
    }
    store.phone = phone;
    store.signedIn = true;
  });
}
export async function logout() {
  update((store) => { store.signedIn = false; });
}
export async function closeAccount(code: string) {
  await wait(600);
  checkCode(code);
  update((store) => Object.assign(store, { phone: null, signedIn: false, plans: [], recent: [] }));
}

export async function searchCommunities(city: string, keyword: string): Promise<Community[]> {
  await wait(260);
  requireSession();
  if (getScenario() === "search_limit") throw new ApiError(429, "搜索太频繁，请一分钟后再试");
  if (getScenario() === "busy") throw new ApiError(503, "户型服务繁忙，请稍后再试");
  const text = keyword.trim();
  return COMMUNITIES.filter((item) => item.city === city && text && item.name.includes(text));
}
export async function searchPlans(community: Community): Promise<FloorPlan[]> {
  await wait(420);
  requireSession();
  if (getScenario() === "search_limit") throw new ApiError(429, "搜索太频繁，请一分钟后再试");
  if (getScenario() === "busy") throw new ApiError(503, "户型服务繁忙，请稍后再试");
  update((store) => { store.recent = [community.id, ...store.recent.filter((id) => id !== community.id)].slice(0, 5); });
  return FLOOR_PLANS.filter((plan) => plan.communityId === community.id);
}
export const recentCommunities = () => read().recent.flatMap((id) => COMMUNITIES.find((item) => item.id === id) ?? []);

export async function importPlan(planId: string): Promise<void> {
  await wait(700);
  requireSession();
  if (getScenario() === "import_limit") throw new ApiError(429, "今天打开的新户型已达上限，请明天再来");
  if (getScenario() === "busy") throw new ApiError(503, "户型服务繁忙，请稍后再试");
}

export async function listPlans(): Promise<SavedPlan[]> {
  await wait(240);
  requireSession();
  return read().plans.sort((a, b) => b.updatedAt - a.updatedAt);
}
export const plansOf = (planId: string) => read().plans.filter((plan) => plan.planId === planId).sort((a, b) => b.updatedAt - a.updatedAt);

export async function getPlan(id: string): Promise<SavedPlan> {
  await wait(240);
  requireSession();
  const plan = read().plans.find((item) => item.id === id);
  if (!plan) throw new ApiError(404, "这份方案不存在或已删除");
  return plan;
}

export async function savePlan(id: string, document: PlanDocument, expectedVersion: number | null): Promise<number> {
  await wait(500);
  requireSession();
  if (takeScenario("save_fail")) throw new ApiError(500, "没有保存成功，请检查网络后重试");
  const store = read();
  const current = store.plans.find((item) => item.id === id);
  if (current && takeScenario("conflict")) {
    // 模拟另一个页面抢先保存：客餐厅换了墙面。
    store.scenario = "normal";
    current.version += 1;
    current.updatedAt = Date.now();
    for (const room of Object.values(current.document.rooms)) if (room.type === "living_dining") room.wallMaterialId = "wall-wood-1";
    write(store);
  }
  if (!current && expectedVersion !== null) throw new ApiError(404, "这份方案不存在或已删除");
  if ((current?.version ?? null) !== expectedVersion) throw new ApiError(409, "这份方案在别处保存过");
  if (!current && store.plans.length >= 50) throw new ApiError(400, "最多保存 50 份方案，请先删除不用的");
  const next: SavedPlan = {
    id,
    planId: document.source.kujialePlanId,
    name: document.name,
    document: clone(document),
    version: (current?.version ?? 0) + 1,
    updatedAt: Date.now(),
  };
  store.plans = [next, ...store.plans.filter((item) => item.id !== id)];
  write(store);
  return next.version;
}
export async function deletePlan(id: string) {
  await wait(240);
  requireSession();
  update((store) => { store.plans = store.plans.filter((plan) => plan.id !== id); });
}

function todayKey() {
  return new Date().toISOString().slice(0, 10);
}

export function getTodayQuota(): { limit: number; used: number; remaining: number } {
  const store = read();
  const used = store.quotaDate === todayKey() ? (store.quotaUsed ?? 0) : 0;
  if (getScenario() === "render_quota_empty") {
    return { limit: DAILY_RENDER_QUOTA, used: DAILY_RENDER_QUOTA, remaining: 0 };
  }
  return { limit: DAILY_RENDER_QUOTA, used, remaining: Math.max(0, DAILY_RENDER_QUOTA - used) };
}

export function listRenderJobs(planId: string): RenderJobRecord[] {
  return (read().renderJobs ?? [])
    .filter((job) => job.planId === planId)
    .sort((a, b) => b.createdAt - a.createdAt);
}

/** 根据对话微调关键词叠加差异化视觉变化，让原型中的 v1→v2 微调肉眼可见。 */
function refineFilterFor(instruction: string): { filter: string; tint: string; note: string } {
  const text = instruction.trim();
  if (/暖|黄|夕阳|柔和|温馨|灯光/.test(text)) {
    return { filter: "brightness(1.06) sepia(0.18) saturate(1.12)", tint: "rgba(255, 206, 138, 0.22)", note: "已调暖室内色温并增强柔和漫反射光感" };
  }
  if (/亮|通透|浅|白|采光|阳光/.test(text)) {
    return { filter: "brightness(1.12) contrast(1.04) saturate(0.95)", tint: "rgba(255, 252, 245, 0.2)", note: "已提升整体采光亮度与墙面通透度" };
  }
  if (/深|胡桃|木|沉稳|复古|暗/.test(text)) {
    return { filter: "brightness(0.92) contrast(1.15) sepia(0.24) saturate(1.18)", tint: "rgba(116, 68, 34, 0.2)", note: "已加深木质调性与空间层次对比" };
  }
  if (/绿植|清爽|自然|绿/.test(text)) {
    return { filter: "brightness(1.03) contrast(1.06) saturate(1.15) hue-rotate(-6deg)", tint: "rgba(182, 214, 186, 0.16)", note: "已强化自然清新色调与软装生机感" };
  }
  return { filter: "contrast(1.08) saturate(1.08) brightness(1.03)", tint: "rgba(242, 226, 204, 0.16)", note: text ? `已按「${text}」完成细节微调` : "已优化材质细节与光影层次" };
}

/** 原型端将真实 4:3 3D 底图（或上一版成片）合成带风格氛围与右下角「AI生成」显式水印的模拟效果图。 */
async function stylizePreviewImage(
  sourceImageUrl: string,
  style: StyleTemplateItem,
  refineInstruction = "",
): Promise<string> {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => {
      const w = 1280;
      const h = 960;
      const canvas = document.createElement("canvas");
      canvas.width = w;
      canvas.height = h;
      const ctx = canvas.getContext("2d");
      if (!ctx) {
        resolve(sourceImageUrl);
        return;
      }
      const refine = refineInstruction ? refineFilterFor(refineInstruction) : null;
      ctx.filter = refine ? refine.filter : style.filter;
      ctx.drawImage(img, 0, 0, w, h);
      ctx.filter = "none";

      // 模拟室内环境光梯度与自然暗角
      const glow = ctx.createRadialGradient(w * 0.35, h * 0.22, 40, w * 0.5, h * 0.5, w * 0.85);
      glow.addColorStop(0, "rgba(255, 248, 232, 0.2)");
      glow.addColorStop(0.55, refine ? refine.tint : style.tint);
      glow.addColorStop(1, "rgba(28, 22, 16, 0.2)");
      ctx.fillStyle = glow;
      ctx.fillRect(0, 0, w, h);

      // 符合《标识办法》GB 45438-2025 的右下角显式标识
      ctx.save();
      ctx.font = '600 22px "PingFang SC", "Microsoft YaHei", sans-serif';
      const label = "AI生成";
      const tw = ctx.measureText(label).width;
      const padX = 14;
      const bx = w - tw - padX * 2 - 22;
      const by = h - 38 - 20;
      ctx.fillStyle = "rgba(24, 20, 16, 0.44)";
      ctx.beginPath();
      ctx.roundRect(bx, by, tw + padX * 2, 36, 8);
      ctx.fill();
      ctx.fillStyle = "rgba(255, 255, 255, 0.92)";
      ctx.textBaseline = "middle";
      ctx.fillText(label, bx + padX, by + 18);
      ctx.restore();

      resolve(canvas.toDataURL("image/jpeg", 0.9));
    };
    img.onerror = () => resolve(sourceImageUrl);
    img.src = sourceImageUrl;
  });
}

export async function createRenderJob(input: {
  planId: string;
  roomId: string;
  roomName: string;
  focalLabel: string;
  styleId: string;
  baseImageUrl: string;
  clayCategories: string[];
  userPrompt?: string;
  parentJob?: RenderJobRecord | null;
}): Promise<RenderJobRecord> {
  requireSession();
  if (takeScenario("render_blank")) {
    throw new ApiError(422, "底图画面异常（空白或纯色），未扣除次数，请重试");
  }
  const quota = getTodayQuota();
  if (quota.remaining <= 0) {
    throw new ApiError(409, "今日 5 次免费生成额度已用完，明天零点自动恢复");
  }
  const style = STYLE_TEMPLATES.find((item) => item.id === input.styleId) ?? STYLE_TEMPLATES[0];
  const parent = input.parentJob ?? null;
  const id = newId();
  const rootJobId = parent ? parent.rootJobId : id;
  const version = parent ? parent.version + 1 : 1;
  const userPrompt = (input.userPrompt ?? "").trim();

  // 扣减 1 次额度
  update((store) => {
    const today = todayKey();
    store.quotaUsed = (store.quotaDate === today ? (store.quotaUsed ?? 0) : 0) + 1;
    store.quotaDate = today;
  });

  await wait(1400);

  const failTimeout = takeScenario("render_timeout");
  const failProvider = !failTimeout && takeScenario("render_fail");
  if (failTimeout || failProvider) {
    const failedJob: RenderJobRecord = {
      id,
      planId: input.planId,
      roomId: input.roomId,
      roomName: input.roomName,
      focalLabel: input.focalLabel,
      styleId: style.id,
      styleName: style.name,
      parentJobId: parent?.id ?? null,
      rootJobId,
      version,
      userPrompt,
      aiSummary: "",
      status: "FAILED",
      baseImageUrl: parent?.baseImageUrl ?? input.baseImageUrl,
      resultImageUrl: null,
      clayCategories: input.clayCategories,
      failureReason: failTimeout ? "生成超时，已自动退还本次额度" : "模型服务暂时波动，已自动退还本次额度",
      quotaRefunded: true,
      width: 1536,
      height: 1152,
      createdAt: Date.now(),
    };
    update((store) => {
      store.quotaUsed = Math.max(0, (store.quotaUsed ?? 1) - 1);
      store.renderJobs = [failedJob, ...(store.renderJobs ?? [])].slice(0, 36);
    });
    return failedJob;
  }

  const sourceForModel = parent?.resultImageUrl ?? input.baseImageUrl;
  const resultImageUrl = await stylizePreviewImage(sourceForModel, style, parent ? userPrompt : "");
  const aiSummary = parent
    ? `${refineFilterFor(userPrompt).note}（基于 v${parent.version} 生成 v${version}）`
    : `已按「${style.name}」完成 ${input.focalLabel} 写实渲染${userPrompt ? `，并融入「${userPrompt}」要求` : ""}。`;

  const job: RenderJobRecord = {
    id,
    planId: input.planId,
    roomId: input.roomId,
    roomName: input.roomName,
    focalLabel: input.focalLabel,
    styleId: style.id,
    styleName: style.name,
    parentJobId: parent?.id ?? null,
    rootJobId,
    version,
    userPrompt,
    aiSummary,
    status: "SUCCEEDED",
    baseImageUrl: parent?.baseImageUrl ?? input.baseImageUrl,
    resultImageUrl,
    clayCategories: input.clayCategories,
    failureReason: null,
    quotaRefunded: false,
    width: 1536,
    height: 1152,
    createdAt: Date.now(),
  };
  update((store) => {
    store.renderJobs = [job, ...(store.renderJobs ?? [])].slice(0, 36);
  });
  return job;
}

export async function submitConsultLead(input: {
  planId: string;
  planName: string;
  renderJobId: string | null;
  styleName: string | null;
  phone: string;
  contactName: string;
  city: string;
  note: string;
}): Promise<ConsultLeadRecord> {
  await wait(450);
  requireSession();
  if (!/^1\d{10}$/.test(input.phone.trim())) throw new ApiError(400, "请输入 11 位手机号");
  if (!input.contactName.trim()) throw new ApiError(400, "请填写您的称呼");
  const lead: ConsultLeadRecord = {
    id: newId(),
    ...input,
    phone: input.phone.trim(),
    contactName: input.contactName.trim(),
    city: input.city.trim() || "深圳",
    note: input.note.trim(),
    createdAt: Date.now(),
  };
  update((store) => {
    store.leads = [lead, ...(store.leads ?? [])];
  });
  return lead;
}
