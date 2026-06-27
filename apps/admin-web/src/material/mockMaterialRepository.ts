import type {
  BrandItem,
  CategoryItem,
  CategoryTreeResponse,
  ProductItem,
} from "../api/material";

type CategoryCreateInput = {
  code: string;
  name: string;
  parent_id?: string;
  sort_order?: number;
  description?: string;
};

type CategoryUpdateInput = {
  name?: string;
  parent_id?: string | null;
  sort_order?: number;
  description?: string;
};

type BrandCreateInput = {
  code: string;
  name: string;
  country?: string;
  description?: string;
};

type BrandUpdateInput = {
  name?: string;
  country?: string;
  description?: string;
};

type ProductCreateInput = {
  code: string;
  name: string;
  category_id: string;
  brand_id: string;
  description?: string;
};

type ProductUpdateInput = {
  name?: string;
  status?: string;
  description?: string;
};

interface CategoryRecord extends Omit<CategoryItem, "children"> {
  deleted?: boolean;
}

interface BrandRecord extends BrandItem {
  deleted?: boolean;
}

interface ProductRecord extends ProductItem {
  deleted?: boolean;
}

const sampleCategories: CategoryRecord[] = [
  { id: "category-metal", code: "metal", name: "金属", parent_id: null, sort_order: 10, description: "工程分类：金属" },
  { id: "category-woodwork", code: "woodwork", name: "木作", parent_id: null, sort_order: 20, description: "工程分类：木作" },
  { id: "category-paint", code: "paint", name: "涂料", parent_id: null, sort_order: 30, description: "工程分类：涂料" },
  { id: "category-ceramic", code: "ceramic", name: "陶瓷", parent_id: null, sort_order: 40, description: "工程分类：陶瓷" },
  { id: "category-equipment", code: "equipment", name: "设备", parent_id: null, sort_order: 50, description: "工程分类：设备" },
  { id: "category-electrical", code: "electrical", name: "电气", parent_id: null, sort_order: 60, description: "工程分类：电气" },
  { id: "category-faucet", code: "faucet", name: "卫浴五金龙头", parent_id: "category-metal", sort_order: 10, description: null },
  { id: "category-import-faucet", code: "import_faucet", name: "进口五金龙头", parent_id: "category-metal", sort_order: 20, description: null },
  { id: "category-wood-floor", code: "wood_floor", name: "木地板", parent_id: "category-woodwork", sort_order: 10, description: null },
  { id: "category-indoor-door", code: "indoor_door", name: "户内门", parent_id: "category-woodwork", sort_order: 20, description: null },
  { id: "category-shower-screen", code: "shower_screen", name: "淋浴屏", parent_id: "category-woodwork", sort_order: 30, description: null },
  { id: "category-wall-paint", code: "wall_paint", name: "内墙涂料", parent_id: "category-paint", sort_order: 10, description: null },
  { id: "category-wallpaper", code: "wallpaper", name: "壁纸", parent_id: "category-paint", sort_order: 20, description: null },
  { id: "category-wall-cloth", code: "wall_cloth", name: "墙布", parent_id: "category-paint", sort_order: 30, description: null },
  { id: "category-wall-floor-tile", code: "wall_floor_tile", name: "室内墙地砖", parent_id: "category-ceramic", sort_order: 10, description: null },
  { id: "category-stone", code: "stone", name: "石材", parent_id: "category-ceramic", sort_order: 20, description: null },
  { id: "category-sanitary", code: "sanitary", name: "洁具", parent_id: "category-equipment", sort_order: 10, description: null },
  { id: "category-import-sanitary", code: "import_sanitary", name: "进口洁具", parent_id: "category-equipment", sort_order: 20, description: null },
  { id: "category-range-hood", code: "range_hood", name: "油烟机", parent_id: "category-equipment", sort_order: 30, description: null },
  { id: "category-stove", code: "stove", name: "灶具", parent_id: "category-equipment", sort_order: 40, description: null },
  { id: "category-disinfection-cabinet", code: "disinfection_cabinet", name: "消毒柜", parent_id: "category-equipment", sort_order: 50, description: null },
  { id: "category-dishwasher", code: "dishwasher", name: "洗碗机", parent_id: "category-equipment", sort_order: 60, description: null },
  { id: "category-fridge", code: "fridge", name: "冰箱", parent_id: "category-equipment", sort_order: 70, description: null },
  { id: "category-water-purifier", code: "water_purifier", name: "净水器", parent_id: "category-equipment", sort_order: 80, description: null },
  { id: "category-kitchen-appliance-other", code: "kitchen_appliance_other", name: "厨房电器其它", parent_id: "category-equipment", sort_order: 90, description: null },
  { id: "category-import-kitchen-appliance", code: "import_kitchen_appliance", name: "进口厨电", parent_id: "category-equipment", sort_order: 100, description: null },
  { id: "category-bath-heater", code: "bath_heater", name: "浴霸", parent_id: "category-equipment", sort_order: 110, description: null },
  { id: "category-water-heater", code: "water_heater", name: "热水器", parent_id: "category-equipment", sort_order: 120, description: null },
  { id: "category-washer", code: "washer", name: "洗衣机", parent_id: "category-equipment", sort_order: 130, description: null },
  { id: "category-mattress", code: "mattress", name: "床垫", parent_id: "category-equipment", sort_order: 140, description: null },
  { id: "category-smart-home", code: "smart_home", name: "智能家居", parent_id: "category-equipment", sort_order: 150, description: null },
  { id: "category-floor-drain", code: "floor_drain", name: "地漏", parent_id: "category-equipment", sort_order: 160, description: null },
  { id: "category-sink", code: "sink", name: "水槽", parent_id: "category-equipment", sort_order: 170, description: null },
  { id: "category-wall-hung-boiler", code: "wall_hung_boiler", name: "壁挂炉", parent_id: "category-equipment", sort_order: 180, description: null },
  { id: "category-garbage-disposer", code: "garbage_disposer", name: "垃圾处理器", parent_id: "category-equipment", sort_order: 190, description: null },
  { id: "category-air-conditioner", code: "air_conditioner", name: "空调", parent_id: "category-equipment", sort_order: 200, description: null },
  { id: "category-microwave", code: "microwave", name: "微波炉", parent_id: "category-equipment", sort_order: 210, description: null },
  { id: "category-dryer", code: "dryer", name: "干衣机", parent_id: "category-equipment", sort_order: 220, description: null },
  { id: "category-washing-drying-set", code: "washing_drying_set", name: "洗烘套装", parent_id: "category-equipment", sort_order: 230, description: null },
  { id: "category-lighting", code: "lighting", name: "灯具", parent_id: "category-electrical", sort_order: 10, description: null },
  { id: "category-switch-socket", code: "switch_socket", name: "开关插座", parent_id: "category-electrical", sort_order: 20, description: null },
  { id: "category-video-intercom", code: "video_intercom", name: "可视对讲", parent_id: "category-electrical", sort_order: 30, description: null },
  { id: "category-electric-fan", code: "electric_fan", name: "电风扇", parent_id: "category-electrical", sort_order: 40, description: null },
];

const sampleBrands: BrandRecord[] = [
  { id: "brand-central", code: "central", name: "集采精选", country: "中国", status: "active" },
  { id: "brand-fsl", code: "fsl", name: "佛山照明", country: "中国", status: "active" },
  { id: "brand-ronshen", code: "ronshen", name: "容声", country: "中国", status: "active" },
  { id: "brand-hisense", code: "hisense", name: "海信", country: "中国", status: "active" },
  { id: "brand-robam", code: "robam", name: "老板", country: "中国", status: "active" },
  { id: "brand-squirrel", code: "squirrel", name: "小松鼠", country: "中国", status: "active" },
  { id: "brand-midea", code: "midea", name: "美的", country: "中国", status: "active" },
  { id: "brand-panasonic", code: "panasonic", name: "松下", country: "日本", status: "active" },
  { id: "brand-slumberland", code: "slumberland", name: "斯林百兰", country: "英国", status: "active" },
];

function svgProductImage(label: string, accent = "#2563EB"): string {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="720" height="540" viewBox="0 0 720 540">
    <rect width="720" height="540" rx="24" fill="#f8fafc"/>
    <rect x="90" y="112" width="540" height="316" rx="28" fill="#eef2f7"/>
    <circle cx="260" cy="270" r="106" fill="#ffffff" stroke="#d1d5db" stroke-width="12"/>
    <rect x="244" y="202" width="238" height="136" rx="40" fill="#d1d5db"/>
    <rect x="304" y="222" width="170" height="96" rx="30" fill="#6b7280"/>
    <circle cx="316" cy="270" r="48" fill="#111827"/>
    <circle cx="316" cy="270" r="31" fill="none" stroke="${accent}" stroke-width="8"/>
    <path d="M382 230 495 188M382 310l113 42" stroke="#9ca3af" stroke-width="18" stroke-linecap="round"/>
    <text x="360" y="482" text-anchor="middle" font-family="Arial, sans-serif" font-size="30" font-weight="700" fill="#374151">${label}</text>
  </svg>`;
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}

function makeSpecs(input: {
  systemCode: string;
  model: string;
  materialLevel: string;
  unit?: string;
  central?: boolean;
  series?: string;
}): ProductItem["specs"] {
  return [
    { label: "系统编码", value: input.systemCode },
    { label: "型号", value: input.model },
    { label: "规格", value: "-" },
    { label: "材质", value: "-" },
    { label: "净含量", value: "-" },
    { label: "单位", value: input.unit ?? "套" },
    { label: "是否低碳", value: "否" },
    { label: "产地", value: "-" },
    { label: "适用区域", value: "全国" },
    { label: "是否集采", value: input.central ? "是" : "否" },
    { label: "产品系列", value: input.series ?? "TOP系，天字系，悦字系，和字系" },
    { label: "材料档次", value: input.materialLevel },
    { label: "备注", value: "-" },
  ];
}

function createProductRecord(input: {
  id: string;
  code: string;
  name: string;
  categoryId: string;
  brandId: string;
  model: string;
  imageUrl: string;
  tags: string[];
  systemCode?: string;
  materialLevel?: string;
  price?: string;
  detailImageUrl?: string | null;
  usageCount?: number;
  usageRate?: string;
}): ProductRecord {
  const materialLevel = input.materialLevel ?? "S, A, B, C, D";
  const systemCode = input.systemCode ?? `SYS-${input.id.replace(/_/g, "-")}`;
  return {
    id: input.id,
    code: input.code,
    name: input.name,
    category_id: input.categoryId,
    brand_id: input.brandId,
    description: "集采产品 mock 示例",
    status: "active",
    image_url: input.imageUrl,
    detail_image_url: input.detailImageUrl ?? input.imageUrl,
    tags: input.tags,
    model: input.model,
    system_code: systemCode,
    material_level: materialLevel,
    price: input.price ?? "31.02",
    unit: "套",
    usage_count: input.usageCount ?? 2394,
    usage_rate: input.usageRate ?? "30%",
    specs: makeSpecs({ systemCode, model: input.model, materialLevel, central: input.tags.includes("集采") }),
    detail_sections: [
      { title: "产品详情", content: `${input.name}，适用于当前供应链集采产品库的方案选型与算量匹配。` },
      { title: "产品参数", content: `型号：${input.model}；材料档次：${materialLevel}；系统编码：${systemCode}。` },
      { title: "使用场景", content: "适用于住宅、公寓和样板间等装修项目，可在算量单物料匹配中作为候选产品。" },
      { title: "产品3D模型", content: "本阶段为前端 demo 数据，后续接入真实模型文件与预览能力。" },
    ],
  };
}

const modelAssetBase = "/models/第一项资料汇总2026.03.11/集采";

const sampleProducts: ProductRecord[] = [
  createProductRecord({ id: "product-fsl-spotlight-standard", code: "fsl_spotlight_standard", name: "佛山照明嵌入可调式LED射灯（标准款）", categoryId: "category-lighting", brandId: "brand-fsl", model: "标准款", systemCode: "SYS-c-light-jy-sd1", imageUrl: svgProductImage("SYS-c-light-jy-sd1"), tags: ["灯具", "佛山照明", "射灯", "集采", "S级", "A级", "B级", "C级", "D级"] }),
  createProductRecord({ id: "product-fsl-spotlight-premium", code: "fsl_spotlight_premium", name: "佛山照明嵌入可调式LED深藏防眩射灯", categoryId: "category-lighting", brandId: "brand-fsl", model: "高端款", systemCode: "SYS-c-light-jy-sd2", imageUrl: svgProductImage("SYS-c-light-jy-sd2", "#7C3AED"), tags: ["灯具", "佛山照明", "射灯", "防眩", "集采", "S级", "A级", "B级", "C级", "D级"] }),
  createProductRecord({ id: "product-ronshen-bcd125", code: "ronshen_bcd_125d11d", name: "容声冰箱-BCD-125D11D", categoryId: "category-fridge", brandId: "brand-ronshen", model: "BCD-125D11D", systemCode: "SYS-c-rs-bcd125", imageUrl: svgProductImage("SYS-c-rs-bcd125", "#0EA5E9"), tags: ["冰箱", "容声", "集采", "B级", "C级", "D级", "双门"] }),
  createProductRecord({ id: "product-hisense-bcd177", code: "hisense_bcd_177fq", name: "海信冰箱-BCD-177FQ", categoryId: "category-fridge", brandId: "brand-hisense", model: "BCD-177FQ", systemCode: "SYS-c-hx-bcd177", imageUrl: svgProductImage("SYS-c-hx-bcd177", "#64748B"), tags: ["冰箱", "海信", "集采", "B级", "C级", "D级", "双门"] }),
  createProductRecord({ id: "c-288t", code: "c_288t", name: "288T-净水器", categoryId: "category-water-purifier", brandId: "brand-central", model: "288T", imageUrl: `${modelAssetBase}/288T-净水器/主图.png`, tags: ["净水器", "集采", "A级", "白色", "箱体式"] }),
  createProductRecord({ id: "c-750", code: "c_750", name: "750-老板烟机", categoryId: "category-range-hood", brandId: "brand-robam", model: "750", imageUrl: `${modelAssetBase}/750-老板烟机/主图.png`, tags: ["烟机", "老板", "集采", "A级", "黑色", "侧吸"] }),
  createProductRecord({ id: "c-b20d", code: "c_b20d", name: "B20D-小松鼠家用燃气壁挂炉", categoryId: "category-wall-hung-boiler", brandId: "brand-squirrel", model: "B20D", imageUrl: `${modelAssetBase}/B20D-小松鼠家用燃气壁挂炉/主图.jpg`, tags: ["壁挂炉", "小松鼠", "集采", "A级", "白色", "燃气"] }),
  createProductRecord({ id: "c-b30d", code: "c_b30d", name: "B30D-小松鼠壁挂炉天然气", categoryId: "category-wall-hung-boiler", brandId: "brand-squirrel", model: "B30D", imageUrl: `${modelAssetBase}/B30D-小松鼠壁挂炉天然气/主图.jpg`, tags: ["壁挂炉", "小松鼠", "集采", "A级", "白色", "数显"] }),
  createProductRecord({ id: "c-bcd603", code: "c_bcd603", name: "BCD-603WUSGPZM-美的冰箱", categoryId: "category-fridge", brandId: "brand-midea", model: "BCD-603WUSGPZM", imageUrl: `${modelAssetBase}/BCD-603WUSGPZM-美的冰箱/主图.jpg`, tags: ["冰箱", "美的", "集采", "A级", "对开门", "灰色", "金属面板"] }),
  createProductRecord({ id: "c-bh101c", code: "c_bh101c", name: "BH101-C-垃圾处理器", categoryId: "category-garbage-disposer", brandId: "brand-central", model: "BH101-C", imageUrl: `${modelAssetBase}/BH101-C-垃圾处理器/主图.png`, tags: ["垃圾处理器", "集采", "B级", "黑色", "下水道"] }),
  createProductRecord({ id: "c-fcw3002c", code: "c_fcw3002c", name: "F-CW3002C-W-松下电风扇", categoryId: "category-electric-fan", brandId: "brand-panasonic", model: "F-CW3002C-W", imageUrl: `${modelAssetBase}/F-CW3002C-W-松下电风扇/主图.png`, tags: ["电风扇", "松下", "集采", "B级", "白色", "落地扇", "七叶"] }),
  createProductRecord({ id: "c-h600", code: "c_h600", name: "H600-老板洗碗机", categoryId: "category-dishwasher", brandId: "brand-robam", model: "H600", imageUrl: `${modelAssetBase}/H600-老板洗碗机/主图.png`, tags: ["洗碗机", "老板", "集采", "A级", "黑色", "嵌入式"] }),
  createProductRecord({ id: "c-jsq30", code: "c_jsq30", name: "JSQ30-16HPC-美的燃气热水器", categoryId: "category-water-heater", brandId: "brand-midea", model: "JSQ30-16HPC", imageUrl: `${modelAssetBase}/JSQ30-16HPC-美的燃气热水器/主图.jpg`, tags: ["热水器", "美的", "集采", "A级", "白色", "燃气", "恒温"] }),
  createProductRecord({ id: "c-kfr26", code: "c_kfr26", name: "KFR-26GWG3-1-美的空调挂机", categoryId: "category-air-conditioner", brandId: "brand-midea", model: "KFR-26GWG3-1", imageUrl: `${modelAssetBase}/KFR-26GWG3-1-美的空调挂机/主图.jpg`, tags: ["空调", "挂机", "美的", "集采", "A级", "白色", "变频"] }),
  createProductRecord({ id: "c-kfr51", code: "c_kfr51", name: "KFR-51LWPH2-美的空调柜机", categoryId: "category-air-conditioner", brandId: "brand-midea", model: "KFR-51LWPH2", imageUrl: `${modelAssetBase}/KFR-51LWPH2-美的空调柜机/主图.jpg`, tags: ["空调", "柜机", "美的", "集采", "A级", "白色", "圆柱形"] }),
  createProductRecord({ id: "c-m3", code: "c_m3", name: "M3-小松鼠家用燃气壁挂炉", categoryId: "category-wall-hung-boiler", brandId: "brand-squirrel", model: "M3", imageUrl: `${modelAssetBase}/M3-小松鼠家用燃气壁挂炉/主图.jpg`, tags: ["壁挂炉", "小松鼠", "集采", "A级", "白色", "小巧"] }),
  createProductRecord({ id: "c-mh100", code: "c_mh100", name: "MH100-HL0-美的干衣护理机", categoryId: "category-dryer", brandId: "brand-midea", model: "MH100-HL0", imageUrl: `${modelAssetBase}/MH100-HL0-美的干衣护理机/主图.jpg`, tags: ["干衣机", "美的", "集采", "A级", "白色", "滚筒"] }),
  createProductRecord({ id: "c-nher195", code: "c_nher195", name: "NH-ER195-松下洗烘套装", categoryId: "category-washing-drying-set", brandId: "brand-panasonic", model: "NH-ER195", imageUrl: `${modelAssetBase}/NH-ER195-松下洗烘套装/主图.jpg`, tags: ["洗烘套装", "松下", "集采", "A级", "银色", "滚筒", "叠放"] }),
  createProductRecord({ id: "c-t2", code: "c_t2", name: "T2系列-小松鼠家用燃气壁挂炉", categoryId: "category-wall-hung-boiler", brandId: "brand-squirrel", model: "T2", imageUrl: `${modelAssetBase}/T2系列-小松鼠家用燃气壁挂炉/主图.JPEG`, tags: ["壁挂炉", "小松鼠", "集采", "A级", "白色", "经典款"] }),
  createProductRecord({ id: "c-tr850e", code: "c_tr850e", name: "TR850E-TSBC00-美的嵌入式微波炉", categoryId: "category-microwave", brandId: "brand-midea", model: "TR850E-TSBC00", imageUrl: `${modelAssetBase}/TR850E-TSBC00-美的嵌入式微波炉/主图.png`, tags: ["微波炉", "美的", "集采", "B级", "黑色", "嵌入式", "玻璃面板"] }),
  createProductRecord({ id: "c-wm-bed", code: "c_wm_bed", name: "唯美-斯林百兰床垫", categoryId: "category-mattress", brandId: "brand-slumberland", model: "唯美", imageUrl: `${modelAssetBase}/唯美-斯林百兰床垫/主图.jpg`, tags: ["床垫", "斯林百兰", "集采", "S级", "白色", "弹簧", "厚垫"] }),
  createProductRecord({ id: "c-fh-bed", code: "c_fh_bed", name: "富豪-斯林百兰床垫", categoryId: "category-mattress", brandId: "brand-slumberland", model: "富豪", imageUrl: `${modelAssetBase}/富豪-斯林百兰床垫/主图.jpg`, tags: ["床垫", "斯林百兰", "集采", "S级", "白色", "奢华", "加厚"] }),
  createProductRecord({ id: "c-zm-bed", code: "c_zm_bed", name: "致美-斯林百兰床垫", categoryId: "category-mattress", brandId: "brand-slumberland", model: "致美", imageUrl: `${modelAssetBase}/致美-斯林百兰床垫/主图.jpg`, tags: ["床垫", "斯林百兰", "集采", "S级", "白色", "舒适", "乳胶"] }),
];

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function sortCategories<T extends Pick<CategoryRecord, "name" | "sort_order">>(items: T[]): T[] {
  return [...items].sort((left, right) => left.sort_order - right.sort_order || left.name.localeCompare(right.name, "zh-Hans-CN"));
}

function toCategoryTree(categories: CategoryRecord[]): CategoryItem[] {
  const active = categories.filter((item) => !item.deleted);
  const byParent = active.reduce<Record<string, CategoryRecord[]>>((result, item) => {
    const key = item.parent_id ?? "";
    (result[key] ??= []).push(item);
    return result;
  }, {});

  function build(parentId: string | null): CategoryItem[] {
    return sortCategories(byParent[parentId ?? ""] ?? []).map((item) => ({
      id: item.id,
      code: item.code,
      name: item.name,
      parent_id: item.parent_id,
      sort_order: item.sort_order,
      description: item.description,
      children: build(item.id),
    }));
  }

  return build(null);
}

function requireActive<T extends { id: string; deleted?: boolean }>(items: T[], id: string, message: string): T {
  const item = items.find((candidate) => candidate.id === id && !candidate.deleted);
  if (!item) throw new Error(message);
  return item;
}

function ensureUniqueCode(items: Array<{ code: string; deleted?: boolean }>, code: string, message: string) {
  if (items.some((item) => item.code === code && !item.deleted)) throw new Error(message);
}

function collectCategoryDescendants(categories: CategoryRecord[], rootId: string): Set<string> {
  const result = new Set<string>([rootId]);
  let added = true;
  while (added) {
    added = false;
    for (const category of categories) {
      if (category.deleted || !category.parent_id) continue;
      if (result.has(category.parent_id) && !result.has(category.id)) {
        result.add(category.id);
        added = true;
      }
    }
  }
  return result;
}

export function createMockMaterialRepository() {
  const categories = clone(sampleCategories);
  const brands = clone(sampleBrands);
  const products = clone(sampleProducts);
  let categorySequence = categories.length + 1;
  let brandSequence = brands.length + 1;
  let productSequence = products.length + 1;

  return {
    async listCategories(): Promise<CategoryTreeResponse> {
      return { categories: toCategoryTree(categories) };
    },

    async createCategory(input: CategoryCreateInput): Promise<CategoryItem> {
      const code = input.code.trim();
      const name = input.name.trim();
      if (!code || !name) throw new Error("类目 Code 和名称不能为空");
      ensureUniqueCode(categories, code, "类目 Code 已存在");
      if (input.parent_id) requireActive(categories, input.parent_id, "父级类目不存在");
      const category: CategoryRecord = {
        id: `category-mock-${String(categorySequence).padStart(3, "0")}`,
        code,
        name,
        parent_id: input.parent_id ?? null,
        sort_order: input.sort_order ?? 0,
        description: input.description ?? null,
      };
      categorySequence += 1;
      categories.push(category);
      return { ...clone(category), children: [] };
    },

    async updateCategory(id: string, input: CategoryUpdateInput): Promise<CategoryItem> {
      const category = requireActive(categories, id, "类目不存在");
      if (input.parent_id !== undefined && input.parent_id !== category.parent_id) {
        if (input.parent_id) requireActive(categories, input.parent_id, "父级类目不存在");
        category.parent_id = input.parent_id ?? null;
      }
      if (input.name !== undefined) category.name = input.name;
      if (input.sort_order !== undefined) category.sort_order = input.sort_order;
      if (input.description !== undefined) category.description = input.description;
      return { ...clone(category), children: [] };
    },

    async deleteCategory(id: string): Promise<void> {
      const category = requireActive(categories, id, "类目不存在");
      if (categories.some((item) => item.parent_id === id && !item.deleted)) throw new Error("请先删除子类目");
      if (products.some((item) => item.category_id === id && !item.deleted)) throw new Error("类目已有产品引用");
      category.deleted = true;
    },

    async listBrands(): Promise<{ brands: BrandItem[] }> {
      return { brands: clone(brands.filter((item) => !item.deleted)) };
    },

    async createBrand(input: BrandCreateInput): Promise<BrandItem> {
      const code = input.code.trim();
      const name = input.name.trim();
      if (!code || !name) throw new Error("品牌 Code 和名称不能为空");
      ensureUniqueCode(brands, code, "品牌 Code 已存在");
      const brand: BrandRecord = {
        id: `brand-mock-${String(brandSequence).padStart(3, "0")}`,
        code,
        name,
        country: input.country ?? null,
        status: "active",
      };
      brandSequence += 1;
      brands.push(brand);
      return clone(brand);
    },

    async updateBrand(id: string, input: BrandUpdateInput): Promise<BrandItem> {
      const brand = requireActive(brands, id, "品牌不存在");
      if (input.name !== undefined) brand.name = input.name;
      if (input.country !== undefined) brand.country = input.country;
      return clone(brand);
    },

    async deleteBrand(id: string): Promise<void> {
      const brand = requireActive(brands, id, "品牌不存在");
      if (products.some((item) => item.brand_id === id && !item.deleted)) throw new Error("品牌已有产品引用");
      brand.deleted = true;
    },

    async listProducts(params: { category_id?: string; brand_id?: string; status?: string } = {}): Promise<{ products: ProductItem[] }> {
      return {
        products: clone(products.filter((item) => !item.deleted
          && (!params.category_id || item.category_id === params.category_id)
          && (!params.brand_id || item.brand_id === params.brand_id)
          && (!params.status || item.status === params.status))),
      };
    },

    async searchProducts(params: {
      keyword?: string;
      category_id?: string;
      brand_id?: string;
      status?: string;
      page?: number;
      page_size?: number;
    } = {}): Promise<{ products: ProductItem[]; total: number; page: number; page_size: number }> {
      const keyword = params.keyword?.trim().toLowerCase();
      const categoryIds = params.category_id ? collectCategoryDescendants(categories, params.category_id) : null;
      const matched = products.filter((item) => !item.deleted
        && (!categoryIds || categoryIds.has(item.category_id))
        && (!params.brand_id || item.brand_id === params.brand_id)
        && (!params.status || item.status === params.status)
        && (!keyword
          || item.name.toLowerCase().includes(keyword)
          || item.code.toLowerCase().includes(keyword)
          || (item.model ?? "").toLowerCase().includes(keyword)
          || (item.system_code ?? "").toLowerCase().includes(keyword)));
      const page = Math.max(1, params.page ?? 1);
      const pageSize = Math.max(1, params.page_size ?? 10);
      const start = (page - 1) * pageSize;
      return {
        products: clone(matched.slice(start, start + pageSize)),
        total: matched.length,
        page,
        page_size: pageSize,
      };
    },

    async getProduct(id: string): Promise<ProductItem> {
      return clone(requireActive(products, id, "产品不存在"));
    },

    async createProduct(input: ProductCreateInput): Promise<ProductItem> {
      const code = input.code.trim();
      const name = input.name.trim();
      if (!code || !name) throw new Error("产品 Code 和名称不能为空");
      ensureUniqueCode(products, code, "产品 Code 已存在");
      requireActive(categories, input.category_id, "类目不存在");
      requireActive(brands, input.brand_id, "品牌不存在");
      const product = createProductRecord({
        id: `product-mock-${String(productSequence).padStart(3, "0")}`,
        name,
        code,
        categoryId: input.category_id,
        brandId: input.brand_id,
        model: code,
        imageUrl: svgProductImage(code),
        tags: ["集采"],
      });
      product.description = input.description ?? null;
      productSequence += 1;
      products.push(product);
      return clone(product);
    },

    async updateProduct(id: string, input: ProductUpdateInput): Promise<ProductItem> {
      const product = requireActive(products, id, "产品不存在");
      if (input.name !== undefined) product.name = input.name;
      if (input.status !== undefined) product.status = input.status;
      if (input.description !== undefined) product.description = input.description;
      return clone(product);
    },

    async deleteProduct(id: string): Promise<void> {
      const product = requireActive(products, id, "产品不存在");
      product.deleted = true;
    },
  };
}
