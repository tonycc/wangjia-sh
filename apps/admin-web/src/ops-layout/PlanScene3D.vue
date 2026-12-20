<template>
  <div ref="containerEl" class="scene-3d-shell" data-testid="plan-scene-3d">
    <div v-if="webglError" class="scene-3d-fallback" role="alert">
      <strong>无法初始化 3D 视图</strong>
      <span>{{ webglError }}</span>
    </div>

    <div v-else class="scene-3d-hud">
      <div class="scene-3d-camera-bar" role="group" aria-label="3D 视角切换">
        <button type="button" class="camera-btn" data-testid="camera-bird" @click="applyBirdView">
          鸟瞰
        </button>
        <button type="button" class="camera-btn" data-testid="camera-top" @click="applyTopView">
          俯视
        </button>
        <button type="button" class="camera-btn" data-testid="camera-reset" @click="resetCamera">
          重置
        </button>
      </div>
      <div class="scene-3d-hint">
        左键旋转 · 右键平移 · 滚轮缩放 · 拖动家具移动 · 点击家具或墙面编辑
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { GTAOPass } from "three/examples/jsm/postprocessing/GTAOPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { wallMaterials, type WallMaterial } from "@tonycc/plan-editor";
import {
  MM_TO_M,
  alongWall,
  expandPolygon,
  fitOnWall,
  frontOf,
  glbForwardAlignmentY,
  isDraggable,
  pickWallFace,
  planPointTo3D,
  planRotationTo3D,
  rayAtHeight,
  rayOnVerticalPlane,
  resolvePickTarget,
  scenePointToPlan,
  wallRun,
  wallRunBehind,
  type FurnitureNode3D,
  type OpeningVisual3D,
  type PlacingItem,
  type PlanePolygon,
  type PlanScene3DData,
  type Vec3,
  type WallFace3D,
  type WallRun3D,
} from "./planScene3d";
import { createFloorTextureSet, createWallTexture, type FloorTextureSet } from "./planScene3dTextures";

defineOptions({ name: "PlanScene3D" });

/** 2D 户型坐标，单位为毫米。 */
interface PlanPoint {
  x: number;
  y: number;
}

const props = defineProps<{
  sceneData: PlanScene3DData;
  selectedId: string | null;
  selectedWallRoomId: string | null;
  placing: PlacingItem | null;
  /** 落地家具移到该点、避开墙后的位置；没有地方放得下时为 null。 */
  moveTarget: (id: string, point: PlanPoint) => PlanPoint | null;
  /** 新的落地家具放到该点、避开墙后的位置，尺寸单位为毫米；放不下时为 null。 */
  placeAt: (point: PlanPoint, size: { width: number; depth: number; rotation: number }) => PlanPoint | null;
  /** 墙饰在该点的贴墙位置；附近没有墙时返回 null。 */
  wallMountAt: (point: PlanPoint, size: { width: number; depth: number }) => (PlanPoint & { rotation: number }) | null;
}>();

const emit = defineEmits<{
  select: [id: string | null];
  selectWall: [roomId: string];
  /** 拖动家具松手后的落点；墙饰另带离地高度（毫米）。 */
  move: [id: string, point: PlanPoint, elevation?: number];
  /** 点击放置新家具；点在不能放置的地方时 point 为 null。 */
  place: [point: PlanPoint | null, elevation?: number];
}>();

const containerEl = ref<HTMLElement | null>(null);
const webglError = ref("");

const gltfLoader = new GLTFLoader();
const glbCache = new Map<string, Promise<THREE.Group>>();

function loadGlbTemplate(url: string): Promise<THREE.Group> {
  const existing = glbCache.get(url);
  if (existing) return existing;
  const promise = new Promise<THREE.Group>((resolve, reject) => {
    gltfLoader.load(
      url,
      (gltf: { scene: THREE.Group }) => {
        resolve(gltf.scene);
      },
      undefined,
      (err: unknown) => {
        glbCache.delete(url);
        reject(err);
      },
    );
  });
  glbCache.set(url, promise);
  return promise;
}

let renderer: THREE.WebGLRenderer | null = null;
let composer: EffectComposer | null = null;
let gtaoPass: GTAOPass | null = null;
let scene: THREE.Scene | null = null;
let camera: THREE.PerspectiveCamera | null = null;
let controls: OrbitControls | null = null;
let pmremGenerator: THREE.PMREMGenerator | null = null;
let envRenderTarget: { texture: THREE.Texture; dispose(): void } | null = null;
let floorTextures: FloorTextureSet | null = null;
const wallTextures = new Map<string, THREE.Texture | null>();
let structureGroup: THREE.Group | null = null;
let furnitureGroup: THREE.Group | null = null;
let selectionGroup: THREE.Group | null = null;
let resizeObserver: ResizeObserver | null = null;
let animFrameId = 0;
let hasInitializedCamera = false;

const raycaster = new THREE.Raycaster();
const pointerNdc = new THREE.Vector2();
let pointerDownPos: { x: number; y: number } | null = null;

const DRAG_THRESHOLD_PX = 5;

interface FurnitureDrag {
  item: FurnitureNode3D;
  node: THREE.Object3D;
  pointerId: number;
  /** 按下时命中的点；落地家具沿该点所在的水平面移动，始终跟住指针。 */
  grab: Vec3;
  /** 仅墙饰：当前所沿的墙面，以及按下处相对家具中心的沿墙距离和相对底边的高度。 */
  wall: { run: WallRun3D | null; along: number; up: number } | null;
  /** 当前落点；尚未移动时为 null。 */
  placed: { position: Vec3; rotationY: number; elevation?: number } | null;
  moved: boolean;
}
let drag: FurnitureDrag | null = null;

/** 拖动墙饰时高度变化在此以内视为只沿墙平移。 */
const ELEVATION_SNAP_M = 0.05;

interface Placement {
  position: Vec3;
  rotationY: number;
  elevation?: number;
  valid: boolean;
}
let ghost: THREE.Group | null = null;

let builtStructureKey = "";
const furnitureNodes = new Map<string, { node: THREE.Group; shapeKey: string }>();

function disposeObject3D(root: THREE.Object3D) {
  root.traverse((obj: THREE.Object3D) => {
    if (obj instanceof THREE.Mesh || obj instanceof THREE.LineSegments || obj instanceof THREE.Line) {
      obj.geometry?.dispose();
      const mat = obj.material;
      if (Array.isArray(mat)) {
        mat.forEach((m) => m.dispose());
      } else if (mat) {
        mat.dispose();
      }
    }
  });
}

function clearGroup(group: THREE.Group | null) {
  if (!group) return;
  while (group.children.length > 0) {
    const child = group.children[0];
    group.remove(child);
    disposeObject3D(child);
  }
}

function applyBirdView() {
  if (!camera || !controls) return;
  const { center, radius } = props.sceneData.bounds;
  // 32° 低畸变建筑鸟瞰镜头：高角度俯视，兼顾平面清晰度与立体层次
  const dist = Math.max(7.2, radius * 2.55);
  camera.position.set(center.x + dist * 0.24, dist * 0.92, center.z + dist * 0.56);
  controls.target.set(center.x, 0.25, center.z);
  controls.update();
}

function applyTopView() {
  if (!camera || !controls) return;
  const { center, radius } = props.sceneData.bounds;
  const dist = Math.max(7.8, radius * 2.75);
  camera.position.set(center.x, dist, center.z + 0.02);
  controls.target.set(center.x, 0, center.z);
  controls.update();
}

function resetCamera() {
  applyBirdView();
}

function createWindowAssembly(op: OpeningVisual3D): THREE.Group {
  const group = new THREE.Group();
  group.position.set(op.center.x, op.center.y, op.center.z);
  group.rotation.y = op.rotationY;

  const frameDepth = Math.max(0.06, op.thickness * 0.52);
  const frameBar = 0.042;
  const frameMat = new THREE.MeshStandardMaterial({
    color: 0xe6e8eb,
    roughness: 0.45,
    metalness: 0.15,
  });

  // 上下窗框
  const horizGeom = new THREE.BoxGeometry(op.width, frameBar, frameDepth);
  const topBar = new THREE.Mesh(horizGeom, frameMat);
  topBar.position.y = op.height / 2 - frameBar / 2;
  const bottomBar = new THREE.Mesh(horizGeom.clone(), frameMat.clone());
  bottomBar.position.y = -op.height / 2 + frameBar / 2;
  group.add(topBar, bottomBar);

  // 左右窗框
  const vertGeom = new THREE.BoxGeometry(frameBar, op.height, frameDepth);
  const leftBar = new THREE.Mesh(vertGeom, frameMat.clone());
  leftBar.position.x = -op.width / 2 + frameBar / 2;
  const rightBar = new THREE.Mesh(vertGeom.clone(), frameMat.clone());
  rightBar.position.x = op.width / 2 - frameBar / 2;
  group.add(leftBar, rightBar);

  // 中挺立柱（宽窗自动分格）
  const panes = op.width >= 2.1 ? 3 : op.width >= 1.1 ? 2 : 1;
  for (let i = 1; i < panes; i += 1) {
    const mullion = new THREE.Mesh(
      new THREE.BoxGeometry(0.032, op.height - frameBar * 2, frameDepth * 0.8),
      frameMat.clone(),
    );
    mullion.position.x = -op.width / 2 + (op.width * i) / panes;
    group.add(mullion);
  }

  // 白色内窗台板
  const sillBoard = new THREE.Mesh(
    new THREE.BoxGeometry(op.width + 0.02, 0.024, op.thickness + 0.04),
    new THREE.MeshStandardMaterial({ color: 0xf7f5f1, roughness: 0.65, metalness: 0.02 }),
  );
  sillBoard.position.y = -op.height / 2 + 0.012;
  group.add(sillBoard);

  // 通透淡蓝灰微反光玻璃
  const glass = new THREE.Mesh(
    new THREE.BoxGeometry(Math.max(0.05, op.width - frameBar * 2), Math.max(0.05, op.height - frameBar * 2), 0.014),
    new THREE.MeshPhysicalMaterial({
      color: 0xcbe2ee,
      transparent: true,
      opacity: 0.28,
      roughness: 0.12,
      metalness: 0.08,
    }),
  );
  group.add(glass);

  return group;
}

function createSwingDoorAssembly(op: OpeningVisual3D): THREE.Group {
  const group = new THREE.Group();
  group.position.set(op.center.x, op.center.y, op.center.z);
  group.rotation.y = op.rotationY;

  const frameDepth = op.thickness + 0.016;
  const jambW = 0.042;
  const woodColor = 0xcbb396;
  const frameMat = new THREE.MeshStandardMaterial({ color: woodColor, roughness: 0.72, metalness: 0.02 });

  // 门套（左右 + 顶）
  const leftJamb = new THREE.Mesh(new THREE.BoxGeometry(jambW, op.height, frameDepth), frameMat);
  leftJamb.position.x = -op.width / 2 + jambW / 2;
  const rightJamb = new THREE.Mesh(new THREE.BoxGeometry(jambW, op.height, frameDepth), frameMat.clone());
  rightJamb.position.x = op.width / 2 - jambW / 2;
  const headJamb = new THREE.Mesh(new THREE.BoxGeometry(op.width, jambW, frameDepth), frameMat.clone());
  headJamb.position.y = op.height / 2 - jambW / 2;
  group.add(leftJamb, rightJamb, headJamb);

  // 关闭状态的浅原木色实心门扇（平整闭合在门洞内）
  const leafWidth = Math.max(0.4, op.width - jambW * 2);
  const leafHeight = Math.max(1.2, op.height - jambW);
  const leafMesh = new THREE.Mesh(
    new THREE.BoxGeometry(leafWidth, leafHeight, 0.042),
    new THREE.MeshStandardMaterial({ color: 0xdcc7ab, roughness: 0.66, metalness: 0.02 }),
  );
  leafMesh.position.set(0, -jambW / 2, 0);
  group.add(leafMesh);

  // 简约金属门把手（双面）
  const handleSide = op.hinge === "end" ? -1 : 1;
  const handleX = handleSide * (leafWidth / 2 - 0.09);
  const handleY = -op.height / 2 + 1.0;
  const handleMat = new THREE.MeshStandardMaterial({ color: 0x6f7378, roughness: 0.35, metalness: 0.55 });
  const handleFront = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.022, 0.024), handleMat);
  handleFront.position.set(handleX, handleY, 0.032);
  const handleBack = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.022, 0.024), handleMat.clone());
  handleBack.position.set(handleX, handleY, -0.032);
  group.add(handleFront, handleBack);

  return group;
}

function createSlidingDoorAssembly(op: OpeningVisual3D): THREE.Group {
  const group = new THREE.Group();
  group.position.set(op.center.x, op.center.y, op.center.z);
  group.rotation.y = op.rotationY;

  const frameMat = new THREE.MeshStandardMaterial({ color: 0x5c6066, roughness: 0.48, metalness: 0.25 });
  const glassMat = new THREE.MeshPhysicalMaterial({
    color: 0xcbe0eb,
    transparent: true,
    opacity: 0.26,
    roughness: 0.12,
    metalness: 0.08,
  });

  // 上下轨道框
  const trackDepth = Math.max(0.06, op.thickness * 0.55);
  const topTrack = new THREE.Mesh(new THREE.BoxGeometry(op.width, 0.04, trackDepth), frameMat);
  topTrack.position.y = op.height / 2 - 0.02;
  const bottomTrack = new THREE.Mesh(new THREE.BoxGeometry(op.width, 0.018, trackDepth), frameMat.clone());
  bottomTrack.position.y = -op.height / 2 + 0.009;
  group.add(topTrack, bottomTrack);

  // 双扇错位极窄玻璃门
  const panelW = op.width * 0.52;
  const panelH = Math.max(0.6, op.height - 0.06);
  const offsets: [number, number][] = [
    [-op.width * 0.24, -0.016],
    [op.width * 0.24, 0.016],
  ];
  for (const [px, pz] of offsets) {
    const panel = new THREE.Group();
    panel.position.set(px, 0, pz);
    const glass = new THREE.Mesh(new THREE.BoxGeometry(panelW - 0.04, panelH - 0.04, 0.012), glassMat.clone());
    const leftStile = new THREE.Mesh(new THREE.BoxGeometry(0.028, panelH, 0.024), frameMat.clone());
    leftStile.position.x = -panelW / 2 + 0.014;
    const rightStile = new THREE.Mesh(new THREE.BoxGeometry(0.028, panelH, 0.024), frameMat.clone());
    rightStile.position.x = panelW / 2 - 0.014;
    panel.add(glass, leftStile, rightStile);
    group.add(panel);
  }

  return group;
}

const SKIRT_HEIGHT_M = 0.08;
const SKIRT_PROTRUSION_M = 0.006;

function planeShape(polygon: PlanePolygon): THREE.Shape {
  const toPath = (ring: [number, number][]) => ring.map(([x, y]) => new THREE.Vector2(x, y));
  const shape = new THREE.Shape(toPath(polygon.outer));
  shape.holes = polygon.holes.filter((hole) => hole.length >= 3).map((hole) => new THREE.Path(toPath(hole)));
  return shape;
}

/** 向上拉伸平面多边形；材质分组依次为底面、顶面、侧面。 */
function extrudePolygon(polygon: PlanePolygon, height: number): THREE.ExtrudeGeometry {
  const geometry = new THREE.ExtrudeGeometry(planeShape(polygon), { depth: height, bevelEnabled: false });
  // ExtrudeGeometry 把底面与顶面放在同一分组，且先底后顶、数量相等。
  const [lids, sides] = geometry.groups;
  geometry.clearGroups();
  geometry.addGroup(lids.start, lids.count / 2, 0);
  geometry.addGroup(lids.start + lids.count / 2, lids.count / 2, 1);
  geometry.addGroup(sides.start, sides.count, 2);
  geometry.rotateX(-Math.PI / 2);
  return geometry;
}

function createWallGeometry(faces: WallFace3D[]): THREE.BufferGeometry {
  const positions = faces.flatMap(({ corners }) => corners.flatMap(({ x, y, z }) => [x, y, z]));
  const normals = faces.flatMap(({ normal: { x, y, z } }) => [x, y, z, x, y, z, x, y, z, x, y, z]);
  const uvs = faces.flatMap((face) => face.uvs.flat());
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array(positions), 3));
  geometry.setAttribute("normal", new THREE.BufferAttribute(new Float32Array(normals), 3));
  geometry.setAttribute("uv", new THREE.BufferAttribute(new Float32Array(uvs), 2));
  geometry.setIndex(faces.flatMap((_, i) => [0, 1, 2, 0, 2, 3].map((corner) => i * 4 + corner)));
  return geometry;
}

function wallTexture(material: WallMaterial): THREE.Texture | null {
  let texture = wallTextures.get(material.id);
  if (texture === undefined) {
    texture = createWallTexture(material);
    wallTextures.set(material.id, texture);
  }
  return texture;
}

function buildStructure() {
  if (!structureGroup) return;
  const data = props.sceneData;
  const { rooms, solids, wallFaces, openings, bounds } = data;
  const key = JSON.stringify([rooms, solids, wallFaces, openings, bounds]);
  if (key === builtStructureKey) return;
  builtStructureKey = key;
  clearGroup(structureGroup);

  // 1. 房间地面（与参考图完全一致的四类空间铺装：卧室橡木地板 / 客餐厅暖米大砖 / 卫生间水泥灰砖 / 厨房阳台浅米方砖）
  for (const room of data.rooms) {
    let map: THREE.Texture | null = floorTextures?.default ?? null;
    let roughness = 0.66;
    if (room.material === "wood") {
      map = floorTextures?.wood ?? null;
      roughness = 0.74;
    } else if (room.material === "wet_tile") {
      map = floorTextures?.wetTile ?? null;
      roughness = 0.7;
    } else if (room.material === "kitchen_tile") {
      map = floorTextures?.kitchenTile ?? null;
      roughness = 0.68;
    }
    const baseColor = map ? 0xffffff : room.color;

    for (const poly of room.polygons) {
      const geom = new THREE.ShapeGeometry(planeShape(poly));
      const floorMat = new THREE.MeshStandardMaterial({
        color: baseColor,
        map,
        roughness,
        metalness: 0.02,
        side: THREE.DoubleSide,
      });
      const mesh = new THREE.Mesh(geom, floorMat);
      mesh.rotation.x = -Math.PI / 2;
      mesh.position.y = 0.002;
      mesh.receiveShadow = true;
      mesh.userData.isFloor = true;
      structureGroup.add(mesh);
    }
  }

  // 2. 双色建筑剖面墙体与柱子：顶面沉稳建筑深灰，立面暖白墙漆 (#ebe7df)，墙脚带柔和阴角条
  for (const solid of data.solids) {
    const loadBearing = solid.structure === "load_bearing";
    const sideMat = new THREE.MeshStandardMaterial({ color: 0xebe7df, roughness: 0.9, metalness: 0.0 });
    const capMat = new THREE.MeshStandardMaterial({
      color: loadBearing ? 0x6f747a : 0x7e8389,
      roughness: 0.96,
      metalness: 0.0,
      // 墙体在转角处相互重叠，固定由承重墙覆盖，避免两种顶面颜色闪烁。
      polygonOffset: loadBearing,
      polygonOffsetFactor: -1,
      polygonOffsetUnits: -1,
    });
    const bottomMat = new THREE.MeshStandardMaterial({ color: 0xd5d0c7, roughness: 0.95, metalness: 0.0 });
    for (const polygon of solid.polygons) {
      const mesh = new THREE.Mesh(
        extrudePolygon(polygon, solid.top - solid.bottom),
        [bottomMat, capMat, sideMat],
      );
      mesh.position.y = solid.bottom;
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      structureGroup.add(mesh);

      // 落地墙底阴角踢脚线（增强墙与地面交界处的立体纵深感）
      if (solid.bottom <= 0.05 && solid.top >= SKIRT_HEIGHT_M) {
        const skirtMat = new THREE.MeshStandardMaterial({ color: 0xcbc5ba, roughness: 0.92, metalness: 0.0 });
        const skirtMesh = new THREE.Mesh(
          extrudePolygon(expandPolygon(polygon, SKIRT_PROTRUSION_M), SKIRT_HEIGHT_M),
          [skirtMat, skirtMat, skirtMat],
        );
        skirtMesh.position.y = 0.002;
        // 点踢脚线等同于点它后面的墙面。
        skirtMesh.userData.ignorePick = true;
        structureGroup.add(skirtMesh);
      }
    }
  }

  for (const material of wallMaterials) {
    const faces = data.wallFaces.filter((face) => face.materialId === material.id);
    if (faces.length === 0) continue;
    const map = wallTexture(material);
    structureGroup.add(new THREE.Mesh(
      createWallGeometry(faces),
      new THREE.MeshStandardMaterial({ color: map ? 0xffffff : material.color, map, roughness: 0.9, metalness: 0.0 }),
    ));
  }

  // 整栋户型底部柔和外投影（在纯白画布上呈现淡雅悬浮建筑影）
  if (floorTextures?.contactGlow) {
    const spanX = Math.max(4, data.bounds.maxX - data.bounds.minX) * 1.18;
    const spanZ = Math.max(4, data.bounds.maxZ - data.bounds.minZ) * 1.18;
    const houseGlow = new THREE.Mesh(
      new THREE.PlaneGeometry(spanX, spanZ),
      new THREE.MeshBasicMaterial({
        map: floorTextures.contactGlow,
        transparent: true,
        opacity: 0.24,
        depthWrite: false,
      }),
    );
    houseGlow.rotation.x = -Math.PI / 2;
    houseGlow.position.set(data.bounds.center.x + 0.25, -0.002, data.bounds.center.z + 0.3);
    structureGroup.add(houseGlow);
  }

  // 3. 精致门窗组件
  for (const op of data.openings) {
    if (op.kind === "window") {
      structureGroup.add(createWindowAssembly(op));
    } else if (op.kind === "swing_door") {
      structureGroup.add(createSwingDoorAssembly(op));
    } else if (op.kind === "sliding_door") {
      structureGroup.add(createSlidingDoorAssembly(op));
    }
  }
}

function tagFurnitureGroup(group: THREE.Group, furnitureId: string) {
  group.traverse((child: THREE.Object3D) => {
    child.userData.furnitureId = furnitureId;
    if (child instanceof THREE.Mesh) {
      child.castShadow = true;
      child.receiveShadow = true;
    }
  });
}

function createPlaceholderFurniture(item: FurnitureNode3D): THREE.Group {
  const holder = new THREE.Group();
  const w = item.width;
  const h = item.height;
  const d = item.depth;
  const cat = item.categoryId.toLowerCase();

  if (item.isOutside) {
    const body = new THREE.Mesh(
      new THREE.BoxGeometry(w, h, d),
      new THREE.MeshStandardMaterial({ color: 0xe5a1a1, roughness: 0.78, metalness: 0.02 }),
    );
    body.position.y = h / 2;
    holder.add(body);
    tagFurnitureGroup(holder, item.id);
    return holder;
  }

  // 1. 编织地毯（参考图同款暖亚麻粗编织肌理 + 深一阶包边滚边 + 贴地暗边轮廓）
  if (cat === "rug") {
    const rugH = Math.max(0.016, Math.min(0.026, h));

    // 极薄贴地暗边，凸显地毯边缘厚度与落地层次
    const baseRim = new THREE.Mesh(
      new THREE.PlaneGeometry(w + 0.04, d + 0.04),
      new THREE.MeshBasicMaterial({
        color: 0x5c4c38,
        transparent: true,
        opacity: 0.18,
        depthWrite: false,
      }),
    );
    baseRim.rotation.x = -Math.PI / 2;
    baseRim.position.y = 0.004;
    holder.add(baseRim);

    const rugMat = new THREE.MeshStandardMaterial({
      color: floorTextures?.rugWeave ? 0xffffff : 0xbda789,
      map: floorTextures?.rugWeave ?? null,
      roughness: 0.96,
      metalness: 0.0,
    });
    const rugMesh = new THREE.Mesh(new THREE.BoxGeometry(w, rugH, d), rugMat);
    rugMesh.position.y = rugH / 2 + 0.004;
    holder.add(rugMesh);

    // 四周深一阶同色亚麻包边滚边
    const borderW = Math.min(0.055, Math.min(w, d) * 0.06);
    const borderH = rugH + 0.003;
    const borderMat = new THREE.MeshStandardMaterial({
      color: 0xa48c6d,
      roughness: 0.94,
      metalness: 0.0,
    });
    const topBorder = new THREE.Mesh(new THREE.BoxGeometry(w, borderH, borderW), borderMat);
    topBorder.position.set(0, borderH / 2 + 0.004, -d / 2 + borderW / 2);
    const bottomBorder = new THREE.Mesh(new THREE.BoxGeometry(w, borderH, borderW), borderMat.clone());
    bottomBorder.position.set(0, borderH / 2 + 0.004, d / 2 - borderW / 2);
    const innerD = Math.max(0.02, d - borderW * 2);
    const leftBorder = new THREE.Mesh(new THREE.BoxGeometry(borderW, borderH, innerD), borderMat.clone());
    leftBorder.position.set(-w / 2 + borderW / 2, borderH / 2 + 0.004, 0);
    const rightBorder = new THREE.Mesh(new THREE.BoxGeometry(borderW, borderH, innerD), borderMat.clone());
    rightBorder.position.set(w / 2 - borderW / 2, borderH / 2 + 0.004, 0);
    holder.add(topBorder, bottomBorder, leftBorder, rightBorder);

    tagFurnitureGroup(holder, item.id);
    return holder;
  }

  // 1b. 窗帘（未绑定 3D 家具库 GLB 模型时的程序化兜底简模：窗帘杆 + 柔光白纱 + 两侧波浪褶皱亚麻布帘）
  if (cat === "curtain") {
    const isDrape = item.curtainStyle !== "sheer";
    const rodMat = new THREE.MeshStandardMaterial({
      color: 0x7a7e85,
      roughness: 0.38,
      metalness: 0.45,
    });
    const rod = new THREE.Mesh(new THREE.BoxGeometry(w + 0.04, 0.022, 0.022), rodMat);
    rod.position.set(0, h + 0.012, 0);
    holder.add(rod);

    // 柔光暖白薄纱帘（局部 +Z 靠窗一侧）
    const sheerMat = new THREE.MeshStandardMaterial({
      color: 0xfbf8f2,
      transparent: true,
      opacity: isDrape ? 0.34 : 0.48,
      roughness: 0.92,
      metalness: 0.0,
      depthWrite: false,
    });
    const sheerPanel = new THREE.Mesh(new THREE.BoxGeometry(w * 0.96, h, 0.014), sheerMat);
    sheerPanel.position.set(0, h / 2, d * 0.25);
    holder.add(sheerPanel);

    if (isDrape) {
      const panelW = Math.min(0.44, Math.max(0.2, w * 0.24));
      const pleats = 6;
      const pleatStep = panelW / pleats;
      const pleatR = pleatStep * 0.62;
      const drapeZ = -d * 0.16;
      const lightFabricMat = new THREE.MeshStandardMaterial({
        color: 0xd2c6b4,
        roughness: 0.94,
        metalness: 0.0,
      });
      const deepFabricMat = new THREE.MeshStandardMaterial({
        color: 0xc2b49f,
        roughness: 0.95,
        metalness: 0.0,
      });

      const addDrapeSide = (dirX: -1 | 1) => {
        const outerEdgeX = dirX * (w / 2);
        for (let i = 0; i < pleats; i += 1) {
          const px = outerEdgeX - dirX * (pleatStep * (i + 0.5));
          const waveOffset = (i % 2 === 0 ? 1 : -1) * 0.014;
          const pleatMesh = new THREE.Mesh(
            new THREE.CylinderGeometry(pleatR, pleatR * 1.08, h, 10),
            (i % 2 === 0 ? lightFabricMat : deepFabricMat).clone(),
          );
          pleatMesh.position.set(px, h / 2, drapeZ + waveOffset);
          pleatMesh.scale.set(0.92, 1, 1.15);
          holder.add(pleatMesh);
        }
      };

      addDrapeSide(-1);
      addDrapeSide(1);
    }

    tagFurnitureGroup(holder, item.id);
    return holder;
  }

  // 2. 餐桌椅组合 / 餐桌（原木桌面 + 细腿 + 两侧餐椅）
  if (cat === "dining-set" || cat === "dining-table") {
    const isSet = cat === "dining-set";
    const tableH = Math.min(0.78, Math.max(0.68, h));
    const topThick = 0.045;
    const oakMat = new THREE.MeshStandardMaterial({ color: 0xd4b58e, roughness: 0.68, metalness: 0.02 });
    const legMat = new THREE.MeshStandardMaterial({ color: 0xc2a178, roughness: 0.72, metalness: 0.02 });

    const tableW = isSet ? w * 0.56 : w;
    const tableD = isSet ? d * 0.72 : d;

    // 桌面
    const topMesh = new THREE.Mesh(new THREE.BoxGeometry(tableW, topThick, tableD), oakMat);
    topMesh.position.y = tableH - topThick / 2;
    holder.add(topMesh);

    // 四根细桌腿
    const legH = tableH - topThick;
    const legR = 0.024;
    const legGeom = new THREE.CylinderGeometry(legR, legR * 0.82, legH, 10);
    const lx = tableW / 2 - 0.08;
    const lz = tableD / 2 - 0.08;
    for (const [px, pz] of [
      [-lx, -lz],
      [lx, -lz],
      [-lx, lz],
      [lx, lz],
    ]) {
      const leg = new THREE.Mesh(legGeom.clone(), legMat.clone());
      leg.position.set(px, legH / 2, pz);
      holder.add(leg);
    }

    // 餐桌中心简约果盘装饰
    const bowl = new THREE.Mesh(
      new THREE.CylinderGeometry(0.11, 0.07, 0.04, 16),
      new THREE.MeshStandardMaterial({ color: 0xf4efe6, roughness: 0.55, metalness: 0.02 }),
    );
    bowl.position.set(0, tableH + 0.02, 0);
    holder.add(bowl);

    // 两侧与两端餐椅
    if (isSet) {
      const seatMat = new THREE.MeshStandardMaterial({ color: 0xdec4a2, roughness: 0.72, metalness: 0.02 });
      const backMat = new THREE.MeshStandardMaterial({ color: 0xc8a982, roughness: 0.72, metalness: 0.02 });
      const buildChair = (cx: number, cz: number, rotY: number) => {
        const chair = new THREE.Group();
        chair.position.set(cx, 0, cz);
        chair.rotation.y = rotY;
        const seatW = 0.42;
        const seatD = 0.4;
        const seatH = 0.44;
        const seat = new THREE.Mesh(new THREE.BoxGeometry(seatW, 0.036, seatD), seatMat.clone());
        seat.position.y = seatH;
        const back = new THREE.Mesh(new THREE.BoxGeometry(seatW, 0.36, 0.032), backMat.clone());
        back.position.set(0, seatH + 0.18, -seatD / 2 + 0.018);
        chair.add(seat, back);
        for (const [clx, clz] of [
          [-seatW / 2 + 0.03, -seatD / 2 + 0.03],
          [seatW / 2 - 0.03, -seatD / 2 + 0.03],
          [-seatW / 2 + 0.03, seatD / 2 - 0.03],
          [seatW / 2 - 0.03, seatD / 2 - 0.03],
        ]) {
          const cleg = new THREE.Mesh(new THREE.CylinderGeometry(0.014, 0.012, seatH, 8), legMat.clone());
          cleg.position.set(clx, seatH / 2, clz);
          chair.add(cleg);
        }
        holder.add(chair);
      };

      const alongZ = tableD >= tableW;
      if (alongZ) {
        const countPerSide = tableD >= 1.7 ? 3 : 2;
        const sideOffset = tableW / 2 + 0.22;
        for (let i = 0; i < countPerSide; i += 1) {
          const t = (i / (countPerSide - 1) - 0.5) * Math.max(0.2, tableD - 0.48);
          buildChair(-sideOffset, t, Math.PI / 2);
          buildChair(sideOffset, t, -Math.PI / 2);
        }
        buildChair(0, -tableD / 2 - 0.2, 0);
        buildChair(0, tableD / 2 + 0.2, Math.PI);
      } else {
        const countPerSide = tableW >= 1.7 ? 3 : 2;
        const sideOffset = tableD / 2 + 0.22;
        for (let i = 0; i < countPerSide; i += 1) {
          const t = (i / (countPerSide - 1) - 0.5) * Math.max(0.2, tableW - 0.48);
          buildChair(t, -sideOffset, 0);
          buildChair(t, sideOffset, Math.PI);
        }
        buildChair(-tableW / 2 - 0.2, 0, Math.PI / 2);
        buildChair(tableW / 2 + 0.2, 0, -Math.PI / 2);
      }
    }

    tagFurnitureGroup(holder, item.id);
    return holder;
  }

  // 3. 厨房灶台（奶白柜体 + 浅石台面 + 黑色双灶面与双炉头）
  if (cat === "stove") {
    const cabMat = new THREE.MeshStandardMaterial({ color: 0xf1eee8, roughness: 0.72, metalness: 0.02 });
    const topMat = new THREE.MeshStandardMaterial({ color: 0xf8f6f2, roughness: 0.5, metalness: 0.02 });
    const base = new THREE.Mesh(new THREE.BoxGeometry(w, h - 0.04, d), cabMat);
    base.position.y = (h - 0.04) / 2;
    const counter = new THREE.Mesh(new THREE.BoxGeometry(w + 0.01, 0.04, d + 0.01), topMat);
    counter.position.y = h - 0.02;
    const cooktop = new THREE.Mesh(
      new THREE.BoxGeometry(w * 0.76, 0.016, d * 0.66),
      new THREE.MeshStandardMaterial({ color: 0x24272c, roughness: 0.22, metalness: 0.2 }),
    );
    cooktop.position.y = h + 0.008;
    holder.add(base, counter, cooktop);

    const burnerMat = new THREE.MeshStandardMaterial({ color: 0x454a52, roughness: 0.45, metalness: 0.35 });
    for (const bx of [-w * 0.19, w * 0.19]) {
      const burner = new THREE.Mesh(new THREE.CylinderGeometry(Math.min(w, d) * 0.14, Math.min(w, d) * 0.15, 0.01, 16), burnerMat.clone());
      burner.position.set(bx, h + 0.019, 0);
      holder.add(burner);
    }
    tagFurnitureGroup(holder, item.id);
    return holder;
  }

  // 4. 厨房水槽（奶白柜体 + 浅石台面 + 不锈钢双槽 + 龙头）
  if (cat === "sink") {
    const cabMat = new THREE.MeshStandardMaterial({ color: 0xf1eee8, roughness: 0.72, metalness: 0.02 });
    const topMat = new THREE.MeshStandardMaterial({ color: 0xf8f6f2, roughness: 0.5, metalness: 0.02 });
    const steelMat = new THREE.MeshStandardMaterial({ color: 0xb7bdc4, roughness: 0.32, metalness: 0.55 });
    const base = new THREE.Mesh(new THREE.BoxGeometry(w, h - 0.04, d), cabMat);
    base.position.y = (h - 0.04) / 2;
    const counter = new THREE.Mesh(new THREE.BoxGeometry(w + 0.01, 0.04, d + 0.01), topMat);
    counter.position.y = h - 0.02;
    const rim = new THREE.Mesh(new THREE.BoxGeometry(w * 0.76, 0.012, d * 0.62), steelMat);
    rim.position.y = h + 0.006;
    const basin = new THREE.Mesh(
      new THREE.BoxGeometry(w * 0.66, 0.014, d * 0.5),
      new THREE.MeshStandardMaterial({ color: 0x8f969e, roughness: 0.36, metalness: 0.45 }),
    );
    basin.position.y = h + 0.008;
    const faucet = new THREE.Mesh(new THREE.CylinderGeometry(0.014, 0.016, 0.14, 10), steelMat.clone());
    faucet.position.set(0, h + 0.07, -d * 0.34);
    holder.add(base, counter, rim, basin, faucet);
    tagFurnitureGroup(holder, item.id);
    return holder;
  }

  // 5. 厨房橱柜（奶白柜体 + 浅石台面）
  if (cat === "kitchen-cabinet") {
    const cabMat = new THREE.MeshStandardMaterial({ color: 0xf1eee8, roughness: 0.74, metalness: 0.02 });
    const topMat = new THREE.MeshStandardMaterial({ color: 0xf8f6f2, roughness: 0.5, metalness: 0.02 });
    const base = new THREE.Mesh(new THREE.BoxGeometry(w, h - 0.04, d), cabMat);
    base.position.y = (h - 0.04) / 2;
    const counter = new THREE.Mesh(new THREE.BoxGeometry(w + 0.01, 0.04, d + 0.01), topMat);
    counter.position.y = h - 0.02;
    holder.add(base, counter);
    tagFurnitureGroup(holder, item.id);
    return holder;
  }

  // 6. 冰箱（哑光银灰机身 + 精致门缝）
  if (cat === "refrigerator") {
    const body = new THREE.Mesh(
      new THREE.BoxGeometry(w, h, d),
      new THREE.MeshStandardMaterial({ color: 0xcbd0d6, roughness: 0.38, metalness: 0.25 }),
    );
    body.position.y = h / 2;
    const seamMat = new THREE.MeshStandardMaterial({ color: 0x8a9099, roughness: 0.5, metalness: 0.3 });
    const vSeam = new THREE.Mesh(new THREE.BoxGeometry(0.012, h * 0.96, 0.008), seamMat);
    vSeam.position.set(0, h / 2, -d / 2 - 0.003);
    const hSeam = new THREE.Mesh(new THREE.BoxGeometry(w * 0.96, 0.012, 0.008), seamMat.clone());
    hSeam.position.set(0, h * 0.42, -d / 2 - 0.003);
    holder.add(body, vSeam, hSeam);
    tagFurnitureGroup(holder, item.id);
    return holder;
  }

  // 7. 马桶（洁白陶瓷水箱 + 圆润坐圈）
  if (cat === "toilet") {
    const ceramicMat = new THREE.MeshStandardMaterial({ color: 0xf6f6f4, roughness: 0.26, metalness: 0.04 });
    const tankD = d * 0.3;
    const tank = new THREE.Mesh(new THREE.BoxGeometry(w * 0.92, h, tankD), ceramicMat);
    tank.position.set(0, h / 2, d / 2 - tankD / 2);
    const bowlH = h * 0.52;
    const bowlR = Math.min(w * 0.46, d * 0.34);
    const bowl = new THREE.Mesh(new THREE.CylinderGeometry(bowlR, bowlR * 0.78, bowlH, 18), ceramicMat.clone());
    bowl.position.set(0, bowlH / 2, -d * 0.14);
    const lid = new THREE.Mesh(
      new THREE.CylinderGeometry(bowlR * 0.96, bowlR * 0.96, 0.025, 18),
      new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.22, metalness: 0.02 }),
    );
    lid.position.set(0, bowlH + 0.012, -d * 0.14);
    holder.add(tank, bowl, lid);
    tagFurnitureGroup(holder, item.id);
    return holder;
  }

  // 8. 洗手台 / 浴室柜（浅灰白柜体 + 白色台盆 + 龙头）
  if (cat === "washbasin" || cat === "vanity") {
    const cab = new THREE.Mesh(
      new THREE.BoxGeometry(w, h - 0.05, d),
      new THREE.MeshStandardMaterial({ color: 0xebe8e2, roughness: 0.68, metalness: 0.02 }),
    );
    cab.position.y = (h - 0.05) / 2;
    const counter = new THREE.Mesh(
      new THREE.BoxGeometry(w + 0.01, 0.05, d + 0.01),
      new THREE.MeshStandardMaterial({ color: 0xf8f8f6, roughness: 0.3, metalness: 0.03 }),
    );
    counter.position.y = h - 0.025;
    const basin = new THREE.Mesh(
      new THREE.BoxGeometry(w * 0.64, 0.018, d * 0.58),
      new THREE.MeshStandardMaterial({ color: 0xdcdad5, roughness: 0.35, metalness: 0.05 }),
    );
    basin.position.y = h + 0.004;
    const tap = new THREE.Mesh(
      new THREE.CylinderGeometry(0.012, 0.014, 0.11, 10),
      new THREE.MeshStandardMaterial({ color: 0x9ea5ad, roughness: 0.28, metalness: 0.65 }),
    );
    tap.position.set(0, h + 0.055, d * 0.34);
    holder.add(cab, counter, basin, tap);
    tagFurnitureGroup(holder, item.id);
    return holder;
  }

  // 9. 淋浴房（浅灰防滑底盘 + 极窄灰框透明玻璃隔断）
  if (cat === "shower") {
    const tray = new THREE.Mesh(
      new THREE.BoxGeometry(w, 0.045, d),
      new THREE.MeshStandardMaterial({ color: 0xd4d3ce, roughness: 0.65, metalness: 0.02 }),
    );
    tray.position.y = 0.022;
    const glassH = Math.min(2.05, Math.max(1.75, h));
    const glassMat = new THREE.MeshPhysicalMaterial({
      color: 0xcbe2ee,
      transparent: true,
      opacity: 0.24,
      roughness: 0.12,
      metalness: 0.08,
    });
    const frameMat = new THREE.MeshStandardMaterial({ color: 0x72777e, roughness: 0.4, metalness: 0.4 });

    const frontGlass = new THREE.Mesh(new THREE.BoxGeometry(w, glassH, 0.014), glassMat);
    frontGlass.position.set(0, glassH / 2 + 0.04, -d / 2 + 0.012);
    const sideGlass = new THREE.Mesh(new THREE.BoxGeometry(0.014, glassH, d), glassMat.clone());
    sideGlass.position.set(w / 2 - 0.012, glassH / 2 + 0.04, 0);

    const topFrontBar = new THREE.Mesh(new THREE.BoxGeometry(w, 0.026, 0.028), frameMat);
    topFrontBar.position.set(0, glassH + 0.04, -d / 2 + 0.012);
    const topSideBar = new THREE.Mesh(new THREE.BoxGeometry(0.028, 0.026, d), frameMat.clone());
    topSideBar.position.set(w / 2 - 0.012, glassH + 0.04, 0);

    holder.add(tray, frontGlass, sideGlass, topFrontBar, topSideBar);
    tagFurnitureGroup(holder, item.id);
    return holder;
  }

  // 10. 床头柜（暖橡木小柜 + 柔和暖光小台灯，呼应参考图卧室氛围）
  if (cat === "nightstand") {
    const body = new THREE.Mesh(
      new THREE.BoxGeometry(w, h, d),
      new THREE.MeshStandardMaterial({ color: 0xc9ab84, roughness: 0.72, metalness: 0.02 }),
    );
    body.position.y = h / 2;
    const lampBase = new THREE.Mesh(
      new THREE.CylinderGeometry(0.045, 0.055, 0.06, 12),
      new THREE.MeshStandardMaterial({ color: 0xb8966e, roughness: 0.55, metalness: 0.15 }),
    );
    lampBase.position.set(0, h + 0.03, 0);
    const shadeR = Math.min(w, d) * 0.24;
    const lampShade = new THREE.Mesh(
      new THREE.CylinderGeometry(shadeR * 0.78, shadeR, 0.15, 16),
      new THREE.MeshStandardMaterial({
        color: 0xfff3dc,
        emissive: 0xffd99b,
        emissiveIntensity: 0.52,
        roughness: 0.65,
        metalness: 0.0,
      }),
    );
    lampShade.position.set(0, h + 0.135, 0);
    holder.add(body, lampBase, lampShade);
    tagFurnitureGroup(holder, item.id);
    return holder;
  }

  // 墙饰：背面贴墙（+Z），正面朝房间内（-Z）
  if (item.isWallMounted) {
    const box = (bw: number, bh: number, bd: number, color: number, roughness = 0.7, extra = {}) =>
      new THREE.Mesh(
        new THREE.BoxGeometry(bw, bh, bd),
        new THREE.MeshStandardMaterial({ color, roughness, metalness: 0.02, ...extra }),
      );
    if (cat === "wall-art" || cat === "wall-mirror" || cat === "wall-tv") {
      const border = Math.min(cat === "wall-tv" ? 0.012 : 0.03, w * 0.15, h * 0.15);
      const frame = box(w, h, d * 0.9, item.color);
      frame.position.set(0, h / 2, d * 0.05);
      const face =
        cat === "wall-art"
          ? box(w - border * 2, h - border * 2, d * 0.1, 0xf3ece0, 0.9)
          : cat === "wall-mirror"
            ? box(w - border * 2, h - border * 2, d * 0.1, 0xdfeaee, 0.12, { metalness: 0.35 })
            : box(w - border * 2, h - border * 2, d * 0.1, 0x0b0d0f, 0.25);
      face.position.set(0, h / 2, -d * 0.45);
      holder.add(frame, face);
      if (cat === "wall-art") {
        const picture = box(w * 0.5, h * 0.5, d * 0.02, 0x9fb0a3, 0.95);
        picture.position.set(0, h / 2, -d * 0.51);
        holder.add(picture);
      }
    } else if (cat === "wall-lamp") {
      const plate = box(w * 0.5, h * 0.5, d * 0.2, 0xb39b76, 0.45);
      plate.position.set(0, h / 2, d * 0.4);
      const shadeRadius = Math.min(w, d * 0.8) / 2;
      const shade = new THREE.Mesh(
        new THREE.CylinderGeometry(shadeRadius * 0.75, shadeRadius, h, 24),
        new THREE.MeshStandardMaterial({
          color: item.color,
          emissive: 0xffe2ad,
          emissiveIntensity: 0.45,
          roughness: 0.7,
        }),
      );
      shade.position.set(0, h / 2, -d / 2 + shadeRadius);
      holder.add(plate, shade);
    } else {
      const board = box(w, h, d, item.color);
      board.position.y = h / 2;
      holder.add(board);
    }
    tagFurnitureGroup(holder, item.id);
    return holder;
  }

  // 兜底：柔和暖灰/原木哑光体块 + 顶部柔和前向标识条
  const bodyGeom = new THREE.BoxGeometry(w, h, d);
  const bodyMat = new THREE.MeshStandardMaterial({
    color: item.color,
    roughness: 0.78,
    metalness: 0.02,
  });
  const bodyMesh = new THREE.Mesh(bodyGeom, bodyMat);
  bodyMesh.position.y = h / 2;
  holder.add(bodyMesh);

  const markerWidth = Math.max(0.08, w * 0.36);
  const markerDepth = Math.max(0.035, Math.min(0.09, d * 0.11));
  const markerGeom = new THREE.BoxGeometry(markerWidth, 0.01, markerDepth);
  const markerMat = new THREE.MeshStandardMaterial({
    color: 0xffffff,
    roughness: 0.7,
    transparent: true,
    opacity: 0.55,
  });
  const marker = new THREE.Mesh(markerGeom, markerMat);
  marker.position.set(0, h + 0.006, -d / 2 + markerDepth * 0.8);
  holder.add(marker);

  tagFurnitureGroup(holder, item.id);
  return holder;
}

function fitGlbToBounds(template: THREE.Group, item: FurnitureNode3D): THREE.Group {
  const clone = template.clone(true);
  clone.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(clone);
  const size = new THREE.Vector3();
  const center = new THREE.Vector3();
  box.getSize(size);
  box.getCenter(center);

  const sx = size.x > 1e-4 ? item.width / size.x : 1;
  const sy = size.y > 1e-4 ? item.height / size.y : 1;
  const sz = size.z > 1e-4 ? item.depth / size.z : 1;

  clone.scale.set(sx, sy, sz);
  clone.position.set(-center.x * sx, -box.min.y * sy, -center.z * sz);
  clone.traverse((child: THREE.Object3D) => {
    child.userData.furnitureId = item.id;
    if (child instanceof THREE.Mesh) {
      child.castShadow = true;
      child.receiveShadow = true;
    }
  });

  const wrapper = new THREE.Group();
  wrapper.rotation.y = glbForwardAlignmentY("+Z");
  wrapper.add(clone);
  return wrapper;
}

function furnitureShapeKey(item: FurnitureNode3D): string {
  return JSON.stringify({ ...item, position: null, rotationY: null });
}

/** 只重建外观有变化的家具，其余仅更新位置和朝向。 */
function syncFurniture() {
  if (!furnitureGroup) return;
  const shapeKeys = new Map(props.sceneData.furniture.map((item) => [item.id, furnitureShapeKey(item)]));
  for (const [id, { node, shapeKey }] of furnitureNodes) {
    if (shapeKeys.get(id) === shapeKey) continue;
    furnitureGroup.remove(node);
    disposeObject3D(node);
    furnitureNodes.delete(id);
  }

  for (const item of props.sceneData.furniture) {
    const existing = furnitureNodes.get(item.id);
    const node = existing?.node ?? new THREE.Group();
    node.position.set(item.position.x, item.position.y, item.position.z);
    node.rotation.y = item.rotationY;
    if (existing) continue;
    node.userData.furnitureId = item.id;
    furnitureNodes.set(item.id, { node, shapeKey: shapeKeys.get(item.id) ?? "" });

    const placeholder = createPlaceholderFurniture(item);
    node.add(placeholder);

    // 家具底部柔和贴地接触投影（消除悬浮感，增强体积立体感；地毯与窗帘不需要底影）
    if (floorTextures?.contactGlow && !item.isWallMounted && item.categoryId !== "rug" && item.categoryId !== "curtain") {
      const contactPlane = new THREE.Mesh(
        new THREE.PlaneGeometry(item.width * 1.16, item.depth * 1.16),
        new THREE.MeshBasicMaterial({
          map: floorTextures.contactGlow,
          transparent: true,
          opacity: 0.48,
          depthWrite: false,
        }),
      );
      contactPlane.rotation.x = -Math.PI / 2;
      contactPlane.position.set(0.03, 0.004, 0.04);
      // 底影比家具大，会伸到墙的另一侧。
      contactPlane.userData.ignorePick = true;
      node.add(contactPlane);
    }

    furnitureGroup.add(node);

    if (item.modelGlbUrl) {
      loadGlbTemplate(item.modelGlbUrl)
        .then((template) => {
          if (furnitureNodes.get(item.id)?.node !== node) return;
          const fitted = fitGlbToBounds(template, item);
          node.remove(placeholder);
          disposeObject3D(placeholder);
          node.add(fitted);
        })
        .catch(() => {
          // GLB 加载失败时静默保留真实尺寸体块兜底
        });
    }
  }
}

function updateSelectionHighlight() {
  if (!selectionGroup) return;
  clearGroup(selectionGroup);
  alignSelection();

  const draggedId = drag?.moved ? drag.item.id : null;
  const wallFaces = draggedId
    ? []
    : props.sceneData.wallFaces.filter((face) => face.roomId === props.selectedWallRoomId);
  if (wallFaces.length > 0) {
    selectionGroup.add(new THREE.Mesh(
      createWallGeometry(wallFaces),
      new THREE.MeshBasicMaterial({
        color: 0x14b8a6,
        transparent: true,
        opacity: 0.18,
        depthWrite: false,
        // 与饰面位置相同，略微提前以免闪烁。
        polygonOffset: true,
        polygonOffsetFactor: -1,
        polygonOffsetUnits: -1,
      }),
    ));
  }

  const highlightedId = draggedId ?? props.selectedId;
  const target = highlightedId ? props.sceneData.furniture.find((item) => item.id === highlightedId) : undefined;
  if (!target) return;

  const pad = 0.04;
  const boxGeom = new THREE.BoxGeometry(
    target.width + pad,
    target.height + pad,
    target.depth + pad,
  );
  const wire = new THREE.LineSegments(
    new THREE.EdgesGeometry(boxGeom),
    new THREE.LineBasicMaterial({ color: 0x0f766e, transparent: true, opacity: 0.85 }),
  );
  wire.position.set(
    target.position.x,
    target.position.y + target.height / 2 + pad / 2,
    target.position.z,
  );
  wire.rotation.y = target.rotationY;
  selectionGroup.add(wire);

  if (target.isWallMounted) return;

  // 底部柔和选中光环
  const ringGeom = new THREE.PlaneGeometry(target.width + 0.14, target.depth + 0.14);
  const ringMat = new THREE.MeshBasicMaterial({
    color: 0x14b8a6,
    transparent: true,
    opacity: 0.18,
    side: THREE.DoubleSide,
  });
  const ring = new THREE.Mesh(ringGeom, ringMat);
  ring.rotation.x = -Math.PI / 2;
  ring.rotation.z = target.rotationY;
  ring.position.set(target.position.x, 0.008, target.position.z);
  selectionGroup.add(ring);
}

function resolveFurnitureId(obj: THREE.Object3D | null): string | null {
  let cursor: THREE.Object3D | null = obj;
  while (cursor) {
    if (typeof cursor.userData?.furnitureId === "string") {
      return cursor.userData.furnitureId;
    }
    cursor = cursor.parent;
  }
  return null;
}

function isSeeThrough(obj: THREE.Object3D): boolean {
  return obj instanceof THREE.Mesh && !Array.isArray(obj.material) && obj.material.transparent;
}

type PickResult =
  | { kind: "furniture"; id: string; point: Vec3 }
  | { kind: "wall"; roomId: string };

function aimRaycaster(event: PointerEvent): boolean {
  if (!renderer || !camera) return false;
  const rect = renderer.domElement.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return false;
  pointerNdc.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
  pointerNdc.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;
  raycaster.setFromCamera(pointerNdc, camera);
  // 近裁剪面以内的物体没有画出来，不参与点选。
  const { direction } = raycaster.ray;
  const forward = camera.getWorldDirection(new THREE.Vector3());
  raycaster.near = camera.near / (direction.x * forward.x + direction.y * forward.y + direction.z * forward.z);
  return true;
}

function aimedPoint(distance: number): Vec3 {
  const { origin, direction } = raycaster.ray;
  return {
    x: origin.x + direction.x * distance,
    y: origin.y + direction.y * distance,
    z: origin.z + direction.z * distance,
  };
}

function aimedStructures() {
  return raycaster
    .intersectObjects(structureGroup?.children ?? [], true)
    .filter((hit) => !hit.object.userData.ignorePick)
    .map((hit) => ({
      distance: hit.distance,
      seeThrough: isSeeThrough(hit.object),
      isFloor: Boolean(hit.object.userData.isFloor),
    }));
}

function aimedWall() {
  return pickWallFace(props.sceneData.wallFaces, raycaster.ray.origin, raycaster.ray.direction, raycaster.near);
}

function pick(event: PointerEvent): PickResult | null {
  if (!furnitureGroup || !aimRaycaster(event)) return null;
  const furnitureHit = raycaster
    .intersectObjects(furnitureGroup.children, true)
    .find((hit) => !hit.object.userData.ignorePick);
  const wall = aimedWall();
  const target = resolvePickTarget(furnitureHit?.distance ?? null, wall?.distance ?? null, aimedStructures());
  if (target === "wall" && wall) return { kind: "wall", roomId: wall.face.roomId };
  const id = target === "furniture" && furnitureHit ? resolveFurnitureId(furnitureHit.object) : null;
  if (!id || !furnitureHit) return null;
  return { kind: "furniture", id, point: aimedPoint(furnitureHit.distance) };
}

/** 指针所指、没有被挡住的墙面。 */
function visibleWallRun(): WallRun3D | null {
  const wall = aimedWall();
  if (!wall || resolvePickTarget(null, wall.distance, aimedStructures()) !== "wall") return null;
  return wallRun(props.sceneData.wallFaces, wall.face);
}

/** 指针落在墙饰中心所在平面上的位置；depth 为墙饰厚度 (m)。 */
function aimedAlongWall({ point, normal }: WallRun3D, depth: number): Vec3 | null {
  return rayOnVerticalPlane(raycaster.ray.origin, raycaster.ray.direction, {
    point: { x: point.x + (normal.x * depth) / 2, z: point.z + (normal.z * depth) / 2 },
    normal,
  });
}

/** 墙饰贴在墙面上的位置；center 为其中心，bottom 为底边标高，尺寸单位均为 m。 */
function mountOnWall(
  run: WallRun3D,
  center: { x: number; z: number },
  bottom: number,
  size: { width: number; depth: number; height: number },
) {
  const fitted = fitOnWall(run, center, bottom, size);
  const pose = props.wallMountAt(
    scenePointToPlan(fitted.x, fitted.z),
    { width: size.width / MM_TO_M, depth: size.depth / MM_TO_M },
  );
  if (!pose) return null;
  return {
    position: { ...planPointTo3D(pose.x, pose.y), y: fitted.y },
    rotationY: planRotationTo3D(pose.rotation),
    elevation: Math.round((fitted.y - run.floor) / MM_TO_M),
  };
}

/** 底边标高按离地高度取整到 10mm。 */
function roundBottom(bottom: number, floor: number): number {
  return floor + Math.round((bottom - floor) * 100) / 100;
}

/** 在捕获阶段触发，先于 OrbitControls 决定这次按下是拖家具还是转视角。 */
function onPointerDown(event: PointerEvent) {
  if (drag) {
    // 第二指按下多半是要缩放：放弃拖动，且不让 OrbitControls 把它当成单指旋转。
    cancelDrag();
    event.stopImmediatePropagation();
    return;
  }
  if (!event.isPrimary) {
    // 双指手势不算点击。
    pointerDownPos = null;
    return;
  }
  if (event.button !== 0) return;
  pointerDownPos = { x: event.clientX, y: event.clientY };
  // 按住修饰键时由 OrbitControls 平移视角。
  if (props.placing || event.ctrlKey || event.metaKey || event.shiftKey) return;
  const target = pick(event);
  if (target?.kind !== "furniture" || !renderer || !controls) return;
  const item = props.sceneData.furniture.find(({ id }) => id === target.id);
  const node = furnitureNodes.get(target.id)?.node;
  if (!item || !node || !isDraggable(item)) return;
  drag = {
    item,
    node,
    pointerId: event.pointerId,
    grab: target.point,
    wall: item.isWallMounted ? grabOnWall(item) : null,
    placed: null,
    moved: false,
  };
  controls.enabled = false;
  renderer.domElement.setPointerCapture(event.pointerId);
  window.addEventListener("keydown", onDragKeyDown);
}

function grabOnWall(item: FurnitureNode3D): FurnitureDrag["wall"] {
  const normal = frontOf(item.rotationY);
  const run = wallRunBehind(props.sceneData.wallFaces, item);
  const hit = rayOnVerticalPlane(raycaster.ray.origin, raycaster.ray.direction, { point: item.position, normal });
  if (!hit) return { run, along: 0, up: item.height / 2 };
  const axis = alongWall(normal);
  return {
    run,
    along: (hit.x - item.position.x) * axis.x + (hit.z - item.position.z) * axis.z,
    up: hit.y - item.position.y,
  };
}

function onPointerMove(event: PointerEvent) {
  if (props.placing) {
    // 按住时在转动视角。
    updateGhost(event.buttons === 0 ? placementAt(event) : null);
    return;
  }
  if (!drag || !pointerDownPos || event.pointerId !== drag.pointerId) return;
  if (!drag.moved) {
    if (Math.hypot(event.clientX - pointerDownPos.x, event.clientY - pointerDownPos.y) <= DRAG_THRESHOLD_PX) return;
    drag.moved = true;
    updateSelectionHighlight();
  }
  if (!aimRaycaster(event)) return;
  const placed = drag.wall ? dragOnWall(drag.item, drag.wall) : dragOnFloor(drag.item, drag.grab);
  if (!placed) return;
  drag.placed = placed;
  placeDragged();
}

function dragOnFloor(item: FurnitureNode3D, grab: Vec3): FurnitureDrag["placed"] {
  const point = rayAtHeight(raycaster.ray.origin, raycaster.ray.direction, grab.y);
  if (!point) return null;
  // 视线接近水平时落点会极远，限制在户型范围内。
  const { minX, maxX, minZ, maxZ } = props.sceneData.bounds;
  const target = props.moveTarget(item.id, scenePointToPlan(
    Math.min(maxX, Math.max(minX, item.position.x + point.x - grab.x)),
    Math.min(maxZ, Math.max(minZ, item.position.z + point.z - grab.z)),
  ));
  if (!target) return null;
  return { position: { ...planPointTo3D(target.x, target.y), y: item.position.y }, rotationY: item.rotationY };
}

/** 墙饰移到指针所指的墙上；没有指着墙时沿当前墙面继续移动。 */
function dragOnWall(item: FurnitureNode3D, wall: NonNullable<FurnitureDrag["wall"]>): FurnitureDrag["placed"] {
  wall.run = visibleWallRun() ?? wall.run;
  const hit = wall.run && aimedAlongWall(wall.run, item.depth);
  if (!wall.run || !hit) return null;
  const axis = alongWall(wall.run.normal);
  const bottom = hit.y - wall.up;
  return mountOnWall(
    wall.run,
    { x: hit.x - axis.x * wall.along, z: hit.z - axis.z * wall.along },
    Math.abs(bottom - item.position.y) < ELEVATION_SNAP_M ? item.position.y : roundBottom(bottom, wall.run.floor),
    item,
  );
}

function placeDragged() {
  if (!drag) return;
  const { position, rotationY } = drag.placed ?? drag.item;
  drag.node.position.set(position.x, position.y, position.z);
  drag.node.rotation.y = rotationY;
  alignSelection();
}

/** 选中框按家具原位绘制，拖动时整体跟随。 */
function alignSelection() {
  if (!selectionGroup) return;
  if (!drag?.placed) {
    selectionGroup.position.set(0, 0, 0);
    selectionGroup.rotation.y = 0;
    return;
  }
  const { item: { position: from, rotationY }, placed: { position: to, rotationY: nextRotation } } = drag;
  const angle = nextRotation - rotationY;
  const cos = Math.cos(angle);
  const sin = Math.sin(angle);
  selectionGroup.rotation.y = angle;
  selectionGroup.position.set(
    to.x - (from.x * cos + from.z * sin),
    to.y - from.y,
    to.z - (from.z * cos - from.x * sin),
  );
}

/** 新家具放在指针处的位置；指着被挡住的地方或没有指着墙面时返回 null。 */
function placementAt(event: PointerEvent): Placement | null {
  const item = props.placing;
  if (!item || !aimRaycaster(event)) return null;
  const { origin, direction } = raycaster.ray;
  if (item.isWallMounted) {
    const size = { width: item.width * MM_TO_M, depth: item.depth * MM_TO_M, height: item.height * MM_TO_M };
    const run = visibleWallRun();
    const hit = run && aimedAlongWall(run, size.depth);
    const mounted = hit && mountOnWall(run, hit, roundBottom(hit.y - size.height / 2, run.floor), size);
    return mounted && { ...mounted, valid: true };
  }
  const hit = rayAtHeight(origin, direction, 0);
  if (!hit) return null;
  const distance = Math.hypot(hit.x - origin.x, origin.y, hit.z - origin.z);
  const blocked = aimedStructures().some((other) => !other.isFloor && !other.seeThrough && other.distance < distance - 1e-4);
  if (blocked) return null;
  const point = scenePointToPlan(hit.x, hit.z);
  const spot = props.placeAt(point, { width: item.width, depth: item.depth, rotation: 0 });
  return { position: planPointTo3D((spot ?? point).x, (spot ?? point).y), rotationY: 0, valid: spot !== null };
}

function removeGhost() {
  if (!ghost) return;
  scene?.remove(ghost);
  disposeObject3D(ghost);
  ghost = null;
}

function updateGhost(placement: Placement | null) {
  removeGhost();
  if (!placement || !props.placing || !scene) return;
  const width = props.placing.width * MM_TO_M;
  const height = props.placing.height * MM_TO_M;
  const depth = props.placing.depth * MM_TO_M;
  const color = placement.valid ? 0x14b8a6 : 0xdc2626;
  const box = new THREE.BoxGeometry(width, height, depth);
  ghost = new THREE.Group();
  ghost.add(
    new THREE.Mesh(box, new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.35, depthWrite: false })),
    new THREE.LineSegments(new THREE.EdgesGeometry(box), new THREE.LineBasicMaterial({ color })),
  );
  const { x, y, z } = placement.position;
  ghost.position.set(x, y + height / 2, z);
  ghost.rotation.y = placement.rotationY;
  scene.add(ghost);
}

function onPointerLeave() {
  updateGhost(null);
}

/** 场景更新后继续拖动；按下时输入框失焦提交数值也会触发更新。 */
function resumeDrag() {
  if (!drag) return;
  const { id } = drag.item;
  const item = props.sceneData.furniture.find((candidate) => candidate.id === id);
  const node = furnitureNodes.get(id)?.node;
  if (!item || !node || !isDraggable(item)) {
    cancelDrag();
    return;
  }
  if (drag.wall) drag.wall.up -= item.position.y - drag.item.position.y;
  drag.item = item;
  drag.node = node;
  placeDragged();
}

function endDrag() {
  drag = null;
  pointerDownPos = null;
  if (controls) controls.enabled = true;
  window.removeEventListener("keydown", onDragKeyDown);
}

/** 放弃拖动，家具回到原位。 */
function cancelDrag() {
  if (!drag) return;
  drag.placed = null;
  placeDragged();
  endDrag();
  updateSelectionHighlight();
}

function onDragKeyDown(event: KeyboardEvent) {
  if (event.key === "Escape") cancelDrag();
}

function onPointerUp(event: PointerEvent) {
  if (drag) {
    if (event.pointerId !== drag.pointerId) return;
    const { item, placed, moved } = drag;
    if (moved && !placed) {
      cancelDrag();
      return;
    }
    if (placed) {
      endDrag();
      const { x, z } = placed.position;
      emit("move", item.id, scenePointToPlan(x, z), placed.elevation);
      return;
    }
  }
  const downPos = pointerDownPos;
  endDrag();
  if (event.button !== 0 || !downPos) return;
  if (Math.hypot(event.clientX - downPos.x, event.clientY - downPos.y) > DRAG_THRESHOLD_PX) return;

  if (props.placing) {
    const placement = placementAt(event);
    // 落点无效时也交给页面，由它区分是在房间外还是放不下。
    const point = placement && scenePointToPlan(placement.position.x, placement.position.z);
    emit("place", point, placement?.elevation);
    return;
  }

  const target = pick(event);
  if (target?.kind === "wall") {
    emit("selectWall", target.roomId);
    return;
  }
  emit("select", target?.id ?? null);
}

function initRenderer() {
  const el = containerEl.value;
  if (!el) return;

  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
  } catch {
    webglError.value = "当前浏览器环境不支持 WebGL，无法渲染 3D 视图。";
    return;
  }

  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  // 关闭默认 512px/[-5,5]m 截断硬边斜影，采用柔和贴地 AO 投影与三点柔光呈现建筑渲染质感
  renderer.shadowMap.enabled = false;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.0;

  const width = Math.max(1, el.clientWidth);
  const height = Math.max(1, el.clientHeight);
  renderer.setSize(width, height);
  renderer.domElement.className = "scene-3d-canvas";
  el.appendChild(renderer.domElement);

  scene = new THREE.Scene();
  scene.background = new THREE.Color(0xffffff);

  // 柔和工作室环境反射，提升 GLB 家具木纹/布艺/金属质感同时不洗白墙面明暗
  try {
    pmremGenerator = new THREE.PMREMGenerator(renderer);
    const roomEnv = new RoomEnvironment();
    envRenderTarget = pmremGenerator.fromScene(roomEnv, 0.04);
    scene.environment = envRenderTarget.texture;
    (scene as unknown as { environmentIntensity?: number }).environmentIntensity = 0.32;
    roomEnv.dispose();
  } catch {
    // 环境贴图初始化失败时优雅回退到基础灯光
  }

  floorTextures = createFloorTextureSet();

  // 近裁剪面过小时，远处的饰面会与墙体闪烁。
  camera = new THREE.PerspectiveCamera(32, width / height, 0.3, 150);

  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.maxPolarAngle = Math.PI / 2 - 0.04;
  controls.minDistance = 2.0;
  controls.maxDistance = 60;

  // 明亮通透的建筑三点柔光：保持纯白画布，同时让垂直相邻墙面呈现自然明暗对比
  const hemiLight = new THREE.HemisphereLight(0xffffff, 0xd8d0c4, 0.72);
  scene.add(hemiLight);

  const keyLight = new THREE.DirectionalLight(0xfff9ef, 0.92);
  keyLight.position.set(12, 20, 14);
  scene.add(keyLight);

  const fillLight = new THREE.DirectionalLight(0xedf3fb, 0.34);
  fillLight.position.set(-12, 11, -10);
  scene.add(fillLight);

  structureGroup = new THREE.Group();
  furnitureGroup = new THREE.Group();
  selectionGroup = new THREE.Group();
  scene.add(structureGroup, furnitureGroup, selectionGroup);

  // 接入屏幕空间 GTAO 环境光遮蔽管线：为墙角、踢脚线、门框与家具底部提供自然柔和的建筑级体积纵深
  try {
    composer = new EffectComposer(renderer);
    composer.setSize(width, height);
    composer.addPass(new RenderPass(scene, camera));

    gtaoPass = new GTAOPass(scene, camera, width, height);
    gtaoPass.output = 0;
    gtaoPass.blendIntensity = 0.58;
    gtaoPass.updateGtaoMaterial({
      radius: 0.45,
      distanceExponent: 1.5,
      thickness: 0.55,
      scale: 1.0,
      samples: 12,
    });
    gtaoPass.updatePdMaterial({
      lumaPhi: 10,
      depthPhi: 2,
      normalPhi: 3,
      radius: 4,
      samples: 12,
    });
    composer.addPass(gtaoPass);
    composer.addPass(new OutputPass());
  } catch {
    gtaoPass?.dispose();
    gtaoPass = null;
    composer?.dispose();
    composer = null;
  }

  renderer.domElement.addEventListener("pointerdown", onPointerDown, { capture: true });
  renderer.domElement.addEventListener("pointermove", onPointerMove);
  renderer.domElement.addEventListener("pointerleave", onPointerLeave);
  renderer.domElement.addEventListener("lostpointercapture", cancelDrag);
  renderer.domElement.addEventListener("pointerup", onPointerUp);

  if (typeof ResizeObserver !== "undefined") {
    resizeObserver = new ResizeObserver(() => {
      if (!containerEl.value || !renderer || !camera) return;
      const w = Math.max(1, containerEl.value.clientWidth);
      const h = Math.max(1, containerEl.value.clientHeight);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
      composer?.setSize(w, h);
      gtaoPass?.setSize(w, h);
    });
    resizeObserver.observe(el);
  }

  buildStructure();
  syncFurniture();
  updateSelectionHighlight();
  applyBirdView();
  hasInitializedCamera = true;

  const animate = () => {
    animFrameId = window.requestAnimationFrame(animate);
    controls?.update();
    if (composer) {
      composer.render();
    } else if (renderer && scene && camera) {
      renderer.render(scene, camera);
    }
  };
  animate();
}

watch(
  () => props.sceneData,
  () => {
    if (!scene) return;
    buildStructure();
    syncFurniture();
    resumeDrag();
    updateSelectionHighlight();
    if (!hasInitializedCamera) {
      applyBirdView();
      hasInitializedCamera = true;
    }
  },
);

watch(
  () => [props.selectedId, props.selectedWallRoomId],
  () => {
    updateSelectionHighlight();
  },
);

watch(() => props.placing, removeGhost);

onMounted(() => {
  initRenderer();
});

onBeforeUnmount(() => {
  cancelDrag();
  removeGhost();
  if (animFrameId) {
    window.cancelAnimationFrame(animFrameId);
    animFrameId = 0;
  }
  resizeObserver?.disconnect();
  resizeObserver = null;
  if (renderer?.domElement) {
    renderer.domElement.removeEventListener("pointerdown", onPointerDown, { capture: true });
    renderer.domElement.removeEventListener("pointermove", onPointerMove);
    renderer.domElement.removeEventListener("pointerleave", onPointerLeave);
    renderer.domElement.removeEventListener("lostpointercapture", cancelDrag);
    renderer.domElement.removeEventListener("pointerup", onPointerUp);
    renderer.domElement.remove();
  }
  controls?.dispose();
  controls = null;
  clearGroup(structureGroup);
  clearGroup(furnitureGroup);
  furnitureNodes.clear();
  clearGroup(selectionGroup);
  floorTextures?.dispose();
  floorTextures = null;
  wallTextures.forEach((texture) => texture?.dispose());
  wallTextures.clear();
  envRenderTarget?.dispose();
  envRenderTarget = null;
  pmremGenerator?.dispose();
  pmremGenerator = null;
  gtaoPass?.dispose();
  gtaoPass = null;
  composer?.dispose();
  composer = null;
  renderer?.dispose();
  renderer = null;
  scene = null;
  camera = null;
});
</script>

<style scoped>
.scene-3d-shell {
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 0;
  overflow: hidden;
  background: #ffffff;
}

.scene-3d-shell :deep(.scene-3d-canvas) {
  display: block;
  width: 100%;
  height: 100%;
  cursor: grab;
}

.scene-3d-shell :deep(.scene-3d-canvas:active) {
  cursor: grabbing;
}

.scene-3d-fallback {
  position: absolute;
  inset: 0;
  display: grid;
  place-content: center;
  justify-items: center;
  gap: 8px;
  padding: 24px;
  color: var(--color-text-secondary);
  text-align: center;
}

.scene-3d-fallback strong {
  color: var(--color-text-heading);
}

.scene-3d-hud {
  position: absolute;
  right: 16px;
  bottom: 16px;
  left: 16px;
  z-index: 2;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  pointer-events: none;
}

.scene-3d-camera-bar {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px;
  background: rgba(255, 255, 255, 0.9);
  backdrop-filter: blur(8px);
  border: 1px solid var(--color-border);
  border-radius: 10px;
  box-shadow: 0 4px 16px rgba(15, 23, 42, 0.06);
  pointer-events: auto;
}

.camera-btn {
  padding: 5px 12px;
  font-size: 12px;
  font-weight: 500;
  color: var(--color-text-primary);
  background: transparent;
  border: none;
  border-radius: 7px;
  cursor: pointer;
  transition: background-color 0.15s ease, color 0.15s ease;
}

.camera-btn:hover {
  background: var(--color-bg-hover);
  color: var(--color-primary);
}

.scene-3d-hint {
  padding: 6px 12px;
  font-size: 12px;
  color: var(--color-text-secondary);
  background: rgba(255, 255, 255, 0.9);
  backdrop-filter: blur(8px);
  border: 1px solid var(--color-border);
  border-radius: 999px;
  box-shadow: 0 2px 10px rgba(15, 23, 42, 0.04);
}
</style>
