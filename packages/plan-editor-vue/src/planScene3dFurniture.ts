/// <reference path="./three.d.ts" />
import * as THREE from "three";
import {
  createFurniture3DBuilder,
  type FurnitureEngine,
  type ProceduralFurnitureOptions,
} from "@tonycc/plan-editor/furniture3d";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { FurnitureNode3D } from "./planScene3d";

export {
  needsWallClear,
  PROCEDURAL_FURNITURE_3D_CATALOG,
  resolveProceduralModelKey,
  STYLE_MODEL_KEYS,
  type ProceduralFurnitureOptions,
} from "@tonycc/plan-editor/furniture3d";

const buildFurniture3D = createFurniture3DBuilder({
  Box3: THREE.Box3,
  BoxGeometry: THREE.BoxGeometry,
  CatmullRomCurve3: THREE.CatmullRomCurve3,
  CircleGeometry: THREE.CircleGeometry,
  CylinderGeometry: THREE.CylinderGeometry,
  DoubleSide: THREE.DoubleSide,
  ExtrudeGeometry: THREE.ExtrudeGeometry,
  Group: THREE.Group,
  LatheGeometry: THREE.LatheGeometry,
  Mesh: THREE.Mesh,
  MeshPhysicalMaterial: THREE.MeshPhysicalMaterial,
  MeshStandardMaterial: THREE.MeshStandardMaterial,
  Shape: THREE.Shape,
  SphereGeometry: THREE.SphereGeometry,
  TorusGeometry: THREE.TorusGeometry,
  TubeGeometry: THREE.TubeGeometry,
  Vector2: THREE.Vector2,
  Vector3: THREE.Vector3,
  RoundedBoxGeometry,
} as unknown as FurnitureEngine<THREE.Group>);

/** 透明部件（玻璃、纱帘）不投影，否则会投下实心阴影；多材质部件只要有不透明的部分就投影。 */
export function shouldCastShadow(mesh: THREE.Mesh): boolean {
  const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
  return materials.some((material) => !material.transparent);
}

function tagFurnitureGroup(
  group: THREE.Group,
  furnitureId: string,
  isOutside: boolean,
  disableCastShadow = false,
) {
  group.traverse((child: THREE.Object3D) => {
    child.userData.furnitureId = furnitureId;
    if (child instanceof THREE.Mesh) {
      child.castShadow = !disableCastShadow && shouldCastShadow(child);
      child.receiveShadow = true;
      if (isOutside && !Array.isArray(child.material)) {
        // 房间外家具保留真实 3D 造型，仅叠加醒目暖红提示色，不再退化为光秃红方块
        const m = child.material as THREE.MeshStandardMaterial & { color?: THREE.Color };
        if (m && "color" in m) {
          m.color = new THREE.Color(0xe59898);
        }
      }
    }
  });
}

/** 构建程序化 3D 家具模型，并标记所属家具、阴影与房间外提示色。 */
export function createProceduralFurniture3D(
  item: FurnitureNode3D,
  options?: ProceduralFurnitureOptions,
): THREE.Group {
  const group = buildFurniture3D(item, options);
  tagFurnitureGroup(group, item.id, item.isOutside, group.userData.proceduralModelKey === "rug");
  return group;
}

/** 合并同材质的部件：参考模型部件多（钢琴近百个），逐个绘制会拖慢每一帧。 */
export function mergeFurnitureMeshes(group: THREE.Group): THREE.Group {
  group.updateMatrixWorld(true);
  const byMaterial = new Map<THREE.Material, THREE.Mesh[]>();
  group.traverse((child) => {
    if (!(child instanceof THREE.Mesh) || Array.isArray(child.material)) return;
    byMaterial.set(child.material, [...(byMaterial.get(child.material) ?? []), child]);
  });

  const merged = new THREE.Group();
  Object.assign(merged.userData, group.userData);
  for (const [material, meshes] of byMaterial) {
    const parts = meshes.map(({ geometry, matrixWorld }) =>
      (geometry.index ? geometry.toNonIndexed() : geometry.clone()).applyMatrix4(matrixWorld));
    const geometry = mergeGeometries(parts);
    parts.forEach((part) => part.dispose());
    if (!geometry) return group;
    const mesh = new THREE.Mesh(geometry, material);
    mesh.castShadow = meshes[0].castShadow;
    mesh.receiveShadow = meshes[0].receiveShadow;
    Object.assign(mesh.userData, meshes[0].userData);
    merged.add(mesh);
  }
  group.traverse((child) => {
    if (child instanceof THREE.Mesh) child.geometry.dispose();
  });
  return merged;
}
