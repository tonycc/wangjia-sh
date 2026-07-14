// 真实家具模型层:布局家具项 → COS 上的 glTF 模型 + fit-to-footprint 摆位。
// 未映射的家具(床头柜/餐椅/衣柜/卫浴/厨房…)由调用方回退到体块 buildFurnitureModelGroup。
// 摆位算法已在 harness(mock-room)验证:映射 → fit-to-footprint(与轴向/单位无关)→ 居中落地 → 朝向 → 摆位。
import type { ThreeNamespace, ThreeObject } from "threejs-miniprogram";
import { env } from "../../config/env";
import type { ThreeFurnitureItem, ThreeSceneData } from "../floorplan/three-scene";
import { getThreeWorldScale, toThreePoint } from "../floorplan/three-scene";

// offsetDeg:模型原生正面与布局朝向的偏差(度),逐模型真机微调,使正面朝对。
export type FurnitureModelDef = { file: string; offsetDeg: number };

// 名称关键词 → 模型。顺序:更具体的在前(餐边柜 先于 边柜)。
const REGISTRY: { def: FurnitureModelDef; keyword: string }[] = [
  { keyword: "沙发", def: { file: "sofa", offsetDeg: 0 } },
  { keyword: "茶几", def: { file: "coffee_table_marina", offsetDeg: 0 } },
  { keyword: "餐桌", def: { file: "dining_set", offsetDeg: 0 } },
  { keyword: "电视柜", def: { file: "tv_stand_merlin", offsetDeg: 0 } },
  { keyword: "餐边柜", def: { file: "dlx_-_wooden_sideboard", offsetDeg: 0 } },
  { keyword: "边柜", def: { file: "dlx_-_wooden_sideboard", offsetDeg: 0 } },
  { keyword: "落地灯", def: { file: "lamp", offsetDeg: 0 } },
  { keyword: "台灯", def: { file: "lamp", offsetDeg: 0 } },
  { keyword: "床", def: { file: "double_bed_3", offsetDeg: 0 } },
];

// 名称 → 模型定义;命中不了返回 null(调用方走体块)。
export function resolveFurnitureModel(name: string): FurnitureModelDef | null {
  if (name.indexOf("床头柜") >= 0) {
    return null; // 床头柜走体块,别被"床"关键词误命中
  }
  for (const entry of REGISTRY) {
    if (name.indexOf(entry.keyword) >= 0) {
      return entry.def;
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
