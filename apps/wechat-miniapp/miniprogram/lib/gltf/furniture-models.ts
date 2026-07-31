// 真实家具模型层:布局家具项 → COS 上的 glTF 模型 + fit-to-footprint 摆位。
// 未映射的家具(床头柜/衣柜/卫浴/厨房…)由调用方回退到体块 buildFurnitureModelGroup。
// 摆位算法已在 harness(mock-room)验证:映射 → fit-to-footprint(与轴向/单位无关)→ 居中落地 → 朝向 → 摆位。
import type { ThreeNamespace, ThreeObject } from "threejs-miniprogram";
import { env } from "../../config/env";
import type { ThreeFurnitureItem, ThreeSceneData } from "../floorplan/three-scene";
import { getThreeWorldScale, toThreePoint } from "../floorplan/three-scene";

export type FurnitureModelDef = { file: string; offsetDeg: number };

// 每个模型的原生朝向偏移(度,0/90/180/270):让模型正面对齐布局朝向约定。
// 用标定器 pages/model-orient 逐模型定,把这个表整块替换即可。
const MODEL_OFFSETS: Record<string, number> = {
  closet_m34223: 90,
  coffee_table_marina: 0,
  designer_vessel_on_wooden_vanity_unit: 180,
  "dlx_-_wooden_sideboard": 90,
  dining_set: 90,
  double_bed_3: 0,
  lamp: 0,
  low_poly_bedside_table: 90,
  shower_cabin: 90,
  sofa: 90,
  toilet: 0,
  tv_stand_merlin: 90,
};

// 名称关键词 → 模型文件。顺序:更具体的在前(餐边柜 先于 边柜、床头柜 先于 床)。
const REGISTRY: { file: string; keyword: string }[] = [
  { keyword: "沙发", file: "sofa" },
  { keyword: "茶几", file: "coffee_table_marina" },
  { keyword: "餐桌", file: "dining_set" },
  { keyword: "电视柜", file: "tv_stand_merlin" },
  { keyword: "餐边柜", file: "dlx_-_wooden_sideboard" },
  { keyword: "边柜", file: "dlx_-_wooden_sideboard" },
  { keyword: "衣柜", file: "closet_m34223" },
  { keyword: "落地灯", file: "lamp" },
  { keyword: "台灯", file: "lamp" },
  { keyword: "床头柜", file: "low_poly_bedside_table" }, // 必须在 "床" 之前
  { keyword: "床", file: "double_bed_3" },
  { keyword: "马桶", file: "toilet" },
  { keyword: "洗手台", file: "designer_vessel_on_wooden_vanity_unit" }, // 布局求解器用"洗手台"
  { keyword: "浴室柜", file: "designer_vessel_on_wooden_vanity_unit" },
  { keyword: "淋浴", file: "shower_cabin" },
];

// 标定器遍历用:去重后的模型文件列表
export const FURNITURE_MODEL_FILES: string[] = Object.keys(MODEL_OFFSETS);

// 名称 → 模型定义;命中不了返回 null(调用方走体块)。
// 关键词按 REGISTRY 顺序匹配,靠"更具体在前"处理包含关系(床头柜 先于 床)。
export function resolveFurnitureModel(name: string): FurnitureModelDef | null {
  for (const entry of REGISTRY) {
    if (name.indexOf(entry.keyword) >= 0) {
      return { file: entry.file, offsetDeg: MODEL_OFFSETS[entry.file] ?? 0 };
    }
  }
  return null;
}

export function furnitureModelUrl(file: string): string {
  return `${env.furnitureModelBaseUrl}${file}.glb`;
}

// 拆分:已映射(带模型定义)/ 未映射(走体块)
export function splitFurnitureByModel(items: ThreeFurnitureItem[]): {
  mapped: { def: FurnitureModelDef; item: ThreeFurnitureItem }[];
  unmapped: ThreeFurnitureItem[];
} {
  const mapped: { def: FurnitureModelDef; item: ThreeFurnitureItem }[] = [];
  const unmapped: ThreeFurnitureItem[] = [];
  for (const item of items) {
    const def = resolveFurnitureModel(item.name);
    if (def) {
      mapped.push({ def, item });
    } else {
      unmapped.push(item);
    }
  }
  return { mapped, unmapped };
}

// 摆位:把解析好的模型(新克隆)按布局项放置,返回可直接加进场景的组。
// 与体块 buildFurnitureModelGroup 同坐标系(toThreePoint + rotation.y=orientationDeg),保证两者一致。
export function placeFurnitureModel(
  THREE: ThreeNamespace,
  modelGroup: ThreeObject,
  item: ThreeFurnitureItem,
  sceneData: ThreeSceneData,
  offsetDeg: number,
): ThreeObject {
  const scale = getThreeWorldScale(sceneData.bounds);

  // ① 原生朝向偏移:对齐模型正面
  const inner = new THREE.Group();
  inner.add(modelGroup);
  inner.rotation.set(0, (offsetDeg * Math.PI) / 180, 0);
  inner.updateMatrixWorld(true);

  // ② fit-to-footprint:最大水平边 → 布局最大边(与模型原生单位/轴向无关,尺寸永远对)
  const size = new THREE.Box3().setFromObject(inner).getSize(new THREE.Vector3());
  const targetWorld = Math.max(item.widthMm, item.depthMm) * scale;
  const ratio = targetWorld / Math.max(size.x, size.z, 1e-4);
  inner.scale.set(ratio, ratio, ratio);
  inner.updateMatrixWorld(true);

  // ③ 水平居中到原点 + 落地(bottom → 0)
  const box = new THREE.Box3().setFromObject(inner);
  const center = box.getCenter(new THREE.Vector3());
  inner.position.set(-center.x, -box.min.y, -center.z);

  // ④ 外层:绕摆放点转布局朝向,落到世界坐标
  const outer = new THREE.Group();
  outer.add(inner);
  outer.rotation.set(0, (item.orientationDeg * Math.PI) / 180, 0);
  const point = toThreePoint({ x: item.worldX, y: item.worldY }, sceneData.bounds, scale);
  outer.position.set(point.x, 0, point.z);

  // 模型网格开投影(与体块/结构一致)
  outer.traverse((node) => {
    node.castShadow = true;
    node.receiveShadow = true;
  });
  return outer;
}
