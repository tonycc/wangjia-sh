/** 模拟平台接口：数据存在浏览器本地，按原型控制条的场景返回异常。 */
import { clone, importStructure } from "@tonycc/plan-editor";
import { layoutPlan, openDraft, type PlanDocument, type PlanDraft } from "./draft";
import { newId } from "./id";
import { SPECS, mirror, toSnapshot, type SpecKey, type StructureSnapshot } from "./plans";

export type Scenario = "normal" | "search_limit" | "import_limit" | "busy" | "session" | "conflict" | "save_fail";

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
  /** 用其他手机号登录过的账号。 */
  others?: Record<string, Pick<Store, "plans" | "recent">>;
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
  write({ phone: null, signedIn: false, plans: withPlans ? samplePlans(now) : [], recent: [], scenario: "normal" });
}
export function ensureStore() {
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
