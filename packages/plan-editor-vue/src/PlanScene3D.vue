<template>
  <div ref="containerEl" class="scene-3d-shell" :class="{ showcase }" data-testid="plan-scene-3d">
    <div v-if="webglError && !showcase" class="scene-3d-fallback" role="alert">
      <strong>无法初始化 3D 视图</strong>
      <span>{{ webglError }}</span>
    </div>

    <div v-else-if="!showcase" class="scene-3d-hud">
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
        {{ readonly ? "左键旋转 · 右键平移 · 滚轮缩放" : "左键旋转 · 右键平移 · 滚轮缩放 · 拖动家具移动 · 点击家具或墙面编辑" }}
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
/// <reference path="./three.d.ts" />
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
import { createModelLoader } from "./modelLoader";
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
  fitDistance,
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
import {
  createProceduralFurniture3D,
  mergeFurnitureMeshes,
  needsWallClear,
  shouldCastShadow,
} from "./planScene3dFurniture";
import { createFloorTextureSet, createWallTexture, type FloorTextureSet } from "./planScene3dTextures";
import { captureSceneAiBaseFrame, type AiBaseFrameCapture } from "./aiBaseFrame";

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
  selectedWallFaceKeys?: readonly string[] | null;
  placing: PlacingItem | null;
  /** 落地家具移到该点、避开墙后的位置；没有地方放得下时为 null。 */
  moveTarget: (id: string, point: PlanPoint) => PlanPoint | null;
  /** 正在放置的落地家具放到该点、避开墙后的位置；放不下时为 null。 */
  placeAt: (point: PlanPoint) => PlanPoint | null;
  /** 墙饰在该点的贴墙位置；附近没有墙时返回 null。 */
  wallMountAt: (point: PlanPoint, size: { width: number; depth: number }) => (PlanPoint & { rotation: number }) | null;
  /** 返回模型当前可用的下载地址；带上刚才下载失败的地址时会换一个新的。不传则直接用场景数据里的地址。 */
  modelUrl?: (key: string, failedUrl?: string) => Promise<string | undefined>;
  /** 只作展示：画布透明，用户不能操作，镜头和重画时机由使用方在 ready 之后控制。 */
  showcase?: boolean;
  /** 只读取景模式：仅允许镜头旋转、平移与缩放，不拦截家具拖拽与点选编辑。 */
  readonly?: boolean;
}>();

const emit = defineEmits<{
  select: [id: string | null];
  selectWall: [roomId: string, faceKeys: string[]];
  /** 拖动家具松手后的落点；墙饰另带离地高度（毫米）。 */
  move: [id: string, point: PlanPoint, elevation?: number];
  /** 点击放置新家具；点在不能放置的地方时 point 为 null。 */
  place: [point: PlanPoint | null, elevation?: number];
  /** 仅展示模式：场景已搭好并摆好鸟瞰镜头。 */
  ready: [view: SceneView];
}>();

export interface SceneView {
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  renderer: THREE.WebGLRenderer;
}

const containerEl = ref<HTMLElement | null>(null);
const webglError = ref("");

const gltfLoader = new GLTFLoader();
const loadModel = createModelLoader(
  (url) => new Promise<THREE.Group>((resolve, reject) => {
    gltfLoader.load(url, (gltf: { scene: THREE.Group }) => resolve(gltf.scene), undefined, reject);
  }),
  (key, failedUrl) => props.modelUrl?.(key, failedUrl) ?? Promise.resolve(undefined),
);

/** 选中和放置时的颜色，由使用方通过 CSS 变量改成自己的品牌色。 */
let colors = { highlight: "", outline: "", invalid: "" };

function readColors(el: HTMLElement) {
  const style = getComputedStyle(el);
  const read = (name: string, fallback: string) => style.getPropertyValue(name).trim() || fallback;
  colors = {
    highlight: read("--plan-scene-highlight", "#14b8a6"),
    outline: read("--plan-scene-outline", "#0f766e"),
    invalid: read("--plan-scene-invalid", "#dc2626"),
  };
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
let keyLight: THREE.DirectionalLight | null = null;
let keyLightTarget: THREE.Object3D | null = null;
let structureGroup: THREE.Group | null = null;
let furnitureGroup: THREE.Group | null = null;
let selectionGroup: THREE.Group | null = null;
let resizeObserver: ResizeObserver | null = null;
let animFrameId = 0;
let hasInitializedCamera = false;
const pendingModelLoads = new Set<Promise<void>>();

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

const DEFAULT_CAMERA_FOV = 32;

/** 从 offset 方向看向户型中心，距离不足以看到整套时拉远。 */
function lookFrom(offset: { x: number; y: number; z: number }, distance: number, targetY: number) {
  if (!camera || !controls) return;
  if (camera.fov !== DEFAULT_CAMERA_FOV) {
    camera.fov = DEFAULT_CAMERA_FOV;
    camera.updateProjectionMatrix();
  }
  const { bounds } = props.sceneData;
  const target = new THREE.Vector3(bounds.center.x, targetY, bounds.center.z);
  const position = new THREE.Vector3(bounds.center.x + offset.x * distance, offset.y * distance, bounds.center.z + offset.z * distance);
  const direction = position.clone().sub(target);
  const base = direction.length();
  direction.normalize();
  position.copy(target).addScaledVector(direction, Math.max(base, fitDistance(bounds, target, direction, camera.fov, camera.aspect)));
  camera.position.copy(position);
  controls.target.copy(target);
  controls.update();
}

// 32° 低畸变建筑鸟瞰镜头：高角度俯视，兼顾平面清晰度与立体层次
function applyBirdView() {
  lookFrom({ x: 0.24, y: 0.92, z: 0.56 }, Math.max(7.2, props.sceneData.bounds.radius * 2.55), 0.25);
}

function applyTopView() {
  const distance = Math.max(7.8, props.sceneData.bounds.radius * 2.75);
  lookFrom({ x: 0, y: 1, z: 0.02 / distance }, distance, 0);
}

function resetCamera() {
  applyBirdView();
}

function applyOpeningShadows(root: THREE.Object3D) {
  root.traverse((obj: THREE.Object3D) => {
    if (!(obj instanceof THREE.Mesh)) return;
    obj.castShadow = shouldCastShadow(obj);
    obj.receiveShadow = true;
  });
}

/** 根据当前户型包围盒动态贴合太阳光阴影相机，避免阴影截断或像素化。 */
function updateSunShadowBounds() {
  if (!keyLight || !keyLightTarget) return;
  const { center, radius, maxY } = props.sceneData.bounds;
  const span = Math.max(6, radius * 1.45 + maxY * 1.2);
  const sunDist = Math.max(18, span * 2.2);
  keyLightTarget.position.set(center.x, 0, center.z);
  keyLightTarget.updateMatrixWorld();
  // 上午约 10:30 建筑日照角度：斜向软影清晰勾勒墙体与窗洞采光
  keyLight.position.set(
    center.x + sunDist * 0.52,
    sunDist * 0.88,
    center.z + sunDist * 0.36,
  );
  const shadowCam = keyLight.shadow.camera;
  shadowCam.left = -span;
  shadowCam.right = span;
  shadowCam.top = span;
  shadowCam.bottom = -span;
  shadowCam.near = Math.max(1, sunDist * 0.15);
  shadowCam.far = sunDist * 2.8 + maxY * 2;
  shadowCam.updateProjectionMatrix();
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
    let roughness = 0.46;
    if (room.material === "wood") {
      map = floorTextures?.wood ?? null;
      roughness = 0.58;
    } else if (room.material === "wet_tile") {
      map = floorTextures?.wetTile ?? null;
      roughness = 0.6;
    } else if (room.material === "kitchen_tile") {
      map = floorTextures?.kitchenTile ?? null;
      roughness = 0.5;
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

  // 2. 双色建筑剖面墙体与柱子：高对比深炭灰墙顶，立面暖白墙漆 (#ebe7df)，飘窗台体使用暖浅石材台面
  for (const solid of data.solids) {
    const loadBearing = solid.structure === "load_bearing";
    const baySill = solid.structure === "bay_sill";
    const sideMat = new THREE.MeshStandardMaterial({ color: 0xebe7df, roughness: 0.9, metalness: 0.0 });
    const capMat = new THREE.MeshStandardMaterial({
      color: baySill ? 0xe6e0d6 : loadBearing ? 0x2b2926 : 0x383531,
      roughness: baySill ? 0.58 : 0.94,
      metalness: baySill ? 0.02 : 0.0,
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
        skirtMesh.receiveShadow = true;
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
    const faceMesh = new THREE.Mesh(
      createWallGeometry(faces),
      new THREE.MeshStandardMaterial({ color: map ? 0xffffff : material.color, map, roughness: 0.9, metalness: 0.0 }),
    );
    faceMesh.receiveShadow = true;
    structureGroup.add(faceMesh);
  }

  // 室外透明承影地面：在暖灰画布上接收真实外墙与门窗日照投影
  const groundSpan = Math.max(24, data.bounds.radius * 5.5);
  const shadowCatcher = new THREE.Mesh(
    new THREE.PlaneGeometry(groundSpan, groundSpan),
    new THREE.ShadowMaterial({ opacity: 0.28, depthWrite: false }),
  );
  shadowCatcher.rotation.x = -Math.PI / 2;
  shadowCatcher.position.set(data.bounds.center.x, -0.004, data.bounds.center.z);
  shadowCatcher.receiveShadow = true;
  shadowCatcher.userData.ignorePick = true;
  structureGroup.add(shadowCatcher);

  // 3. 精致门窗组件（窗框与门扇投射真实阴影，玻璃保持透光不投黑影）
  for (const op of data.openings) {
    let assembly: THREE.Group | null = null;
    if (op.kind === "window") {
      assembly = createWindowAssembly(op);
    } else if (op.kind === "swing_door") {
      assembly = createSwingDoorAssembly(op);
    } else if (op.kind === "sliding_door") {
      assembly = createSlidingDoorAssembly(op);
    }
    if (assembly) {
      applyOpeningShadows(assembly);
      structureGroup.add(assembly);
    }
  }

  updateSunShadowBounds();
}

function createProceduralFurniture(item: FurnitureNode3D): THREE.Group {
  return mergeFurnitureMeshes(createProceduralFurniture3D(item, {
    envMap: envRenderTarget?.texture ?? null,
    keepWallClear: needsWallClear(item, props.sceneData),
  }));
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
      child.castShadow = shouldCastShadow(child);
      child.receiveShadow = true;
    }
  });

  const wrapper = new THREE.Group();
  wrapper.rotation.y = glbForwardAlignmentY("+Z");
  wrapper.add(clone);
  return wrapper;
}

function furnitureShapeKey(item: FurnitureNode3D): string {
  const keepWallClear = needsWallClear(item, props.sceneData);
  // 下载地址会随目录刷新而变，不算外观变化。
  return JSON.stringify({ ...item, position: null, rotationY: null, modelGlbUrl: null, keepWallClear });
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
    node.userData.categoryId = item.categoryId;
    node.userData.isRealGlb = false;
    furnitureNodes.set(item.id, { node, shapeKey: shapeKeys.get(item.id) ?? "" });

    const procedural = createProceduralFurniture(item);
    node.add(procedural);

    // 家具底部轻度贴地接触影（配合真实方向光阴影与 GTAO，避免底边过黑）
    if (floorTextures?.contactGlow && !item.isWallMounted && item.categoryId !== "rug" && item.categoryId !== "curtain") {
      const contactPlane = new THREE.Mesh(
        new THREE.PlaneGeometry(item.width * 1.12, item.depth * 1.12),
        new THREE.MeshBasicMaterial({
          map: floorTextures.contactGlow,
          transparent: true,
          opacity: 0.18,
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
      const task = loadModel(item.modelKey ?? item.modelGlbUrl, item.modelGlbUrl)
        .then((template) => {
          if (furnitureNodes.get(item.id)?.node !== node) return;
          const fitted = fitGlbToBounds(template, item);
          node.remove(procedural);
          disposeObject3D(procedural);
          node.add(fitted);
          node.userData.isRealGlb = true;
        })
        .catch(() => {
          // GLB 加载失败时静默保留程序化 3D 家具模型
        })
        .finally(() => {
          pendingModelLoads.delete(task);
        });
      pendingModelLoads.add(task);
    }
  }
}

function updateSelectionHighlight() {
  if (!selectionGroup) return;
  clearGroup(selectionGroup);
  alignSelection();

  const draggedId = drag?.moved ? drag.item.id : null;
  const activeFaceKeySet = props.selectedWallFaceKeys && props.selectedWallFaceKeys.length > 0
    ? new Set(props.selectedWallFaceKeys)
    : null;
  const wallFaces = draggedId
    ? []
    : props.sceneData.wallFaces.filter((face) => {
        if (face.roomId !== props.selectedWallRoomId) return false;
        return activeFaceKeySet ? (face.faceKey !== null && activeFaceKeySet.has(face.faceKey)) : true;
      });
  if (wallFaces.length > 0) {
    selectionGroup.add(new THREE.Mesh(
      createWallGeometry(wallFaces),
      new THREE.MeshBasicMaterial({
        color: colors.highlight,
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
    new THREE.LineBasicMaterial({ color: colors.outline, transparent: true, opacity: 0.85 }),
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
    color: colors.highlight,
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
  | { kind: "wall"; roomId: string; faceKeys: string[] };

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
  if (target === "wall" && wall) {
    const run = wallRun(props.sceneData.wallFaces, wall.face);
    const faceKeys = [...new Set(run.faces.map((face) => face.faceKey).filter((key): key is string => Boolean(key)))];
    return { kind: "wall", roomId: wall.face.roomId, faceKeys };
  }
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
  if (props.readonly) return;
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
  // 触屏上先点选才能拖动，否则画面上到处是家具，很难转动视角。
  if (event.pointerType === "touch" && target.id !== props.selectedId) return;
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
  if (props.readonly) return;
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
  const spot = props.placeAt(point);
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
  const color = placement.valid ? colors.highlight : colors.invalid;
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
  if (props.readonly) return;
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
    emit("selectWall", target.roomId, target.faceKeys);
    return;
  }
  emit("select", target?.id ?? null);
}

function initRenderer() {
  const el = containerEl.value;
  if (!el) return;
  readColors(el);

  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: Boolean(props.showcase) });
  } catch {
    webglError.value = "当前浏览器环境不支持 WebGL，无法渲染 3D 视图。";
    return;
  }

  // 手机显卡较弱：降低像素比，并关闭下面的环境光遮蔽。展示模式由页面频繁重画，同样从简。
  const light = props.showcase || window.innerWidth < 768;
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, light ? 1.5 : 2));
  // 开启高分辨率柔和方向光阴影（阴影相机范围在 updateSunShadowBounds 中随户型动态贴合）
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.0;

  const width = Math.max(1, el.clientWidth);
  const height = Math.max(1, el.clientHeight);
  renderer.setSize(width, height);
  renderer.domElement.className = "scene-3d-canvas";
  el.appendChild(renderer.domElement);

  scene = new THREE.Scene();
  scene.background = props.showcase ? null : new THREE.Color(0xf4ead9);

  // 柔和工作室环境反射，提升 GLB 家具木纹/布艺/金属质感同时保留清晰日照明暗
  try {
    pmremGenerator = new THREE.PMREMGenerator(renderer);
    const roomEnv = new RoomEnvironment();
    envRenderTarget = pmremGenerator.fromScene(roomEnv, 0.04);
    scene.environment = envRenderTarget.texture;
    (scene as unknown as { environmentIntensity?: number }).environmentIntensity = 0.24;
    roomEnv.dispose();
  } catch {
    // 环境贴图初始化失败时优雅回退到基础灯光
  }

  floorTextures = createFloorTextureSet();

  // 近裁剪面过小时，远处的饰面会与墙体闪烁。
  camera = new THREE.PerspectiveCamera(DEFAULT_CAMERA_FOV, width / height, 0.3, 150);

  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.maxPolarAngle = Math.PI / 2 - 0.04;
  controls.minDistance = 0.6;
  controls.maxDistance = 60;

  // 建筑日照三点布光：暖太阳主光投射清晰斜向软影，配合天光与冷补光保持暗部通透
  const hemiLight = new THREE.HemisphereLight(0xfff9f0, 0xb9a890, 0.75);
  scene.add(hemiLight);

  keyLight = new THREE.DirectionalLight(0xfff0d8, 2.6);
  keyLight.castShadow = true;
  keyLight.shadow.mapSize.set(2048, 2048);
  keyLight.shadow.bias = -0.0004;
  keyLight.shadow.normalBias = 0.025;
  keyLight.shadow.radius = 2.5;
  keyLightTarget = new THREE.Object3D();
  keyLight.target = keyLightTarget;
  scene.add(keyLight, keyLightTarget);

  const fillLight = new THREE.DirectionalLight(0xe4edf8, 0.25);
  fillLight.position.set(-14, 12, -10);
  scene.add(fillLight);

  structureGroup = new THREE.Group();
  furnitureGroup = new THREE.Group();
  selectionGroup = new THREE.Group();
  scene.add(structureGroup, furnitureGroup, selectionGroup);

  // 接入屏幕空间 GTAO 环境光遮蔽管线：与真实太阳投影互补，强化墙角与家具底边纵深
  if (!light) try {
    composer = new EffectComposer(renderer);
    composer.setSize(width, height);
    composer.addPass(new RenderPass(scene, camera));

    gtaoPass = new GTAOPass(scene, camera, width, height);
    gtaoPass.output = 0;
    gtaoPass.blendIntensity = 0.5;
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

  if (props.showcase) {
    controls.enabled = false;
  } else {
    renderer.domElement.addEventListener("pointerdown", onPointerDown, { capture: true });
    renderer.domElement.addEventListener("pointermove", onPointerMove);
    renderer.domElement.addEventListener("pointerleave", onPointerLeave);
    renderer.domElement.addEventListener("lostpointercapture", cancelDrag);
    renderer.domElement.addEventListener("pointerup", onPointerUp);
  }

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

  if (props.showcase) {
    emit("ready", { scene, camera, controls, renderer });
    return;
  }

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
  () => [props.selectedId, props.selectedWallRoomId, props.selectedWallFaceKeys],
  () => {
    updateSelectionHighlight();
  },
);

watch(() => props.placing, removeGhost);

watch(
  () => props.readonly,
  (isReadonly) => {
    if (isReadonly) {
      cancelDrag();
      removeGhost();
    }
  },
);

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
  keyLight?.dispose();
  keyLight = null;
  keyLightTarget = null;
  scene = null;
  camera = null;
});

async function waitForModelsReady(timeoutMs = 8000): Promise<void> {
  if (pendingModelLoads.size === 0) return;
  const all = Promise.allSettled([...pendingModelLoads]);
  await Promise.race([
    all,
    new Promise<void>((resolve) => window.setTimeout(resolve, timeoutMs)),
  ]);
}

function setCameraPose(
  eye: { x: number; y: number; z: number },
  target: { x: number; y: number; z: number },
  fovV?: number,
) {
  if (!camera || !controls) return;
  if (typeof fovV === "number" && Number.isFinite(fovV) && fovV > 10 && fovV < 120) {
    camera.fov = fovV;
    camera.updateProjectionMatrix();
  }
  camera.position.set(eye.x, eye.y, eye.z);
  controls.target.set(target.x, target.y, target.z);
  controls.update();
}

async function captureAiBaseFrame(options?: {
  width?: number;
  height?: number;
  quality?: number;
  maxBytes?: number;
}): Promise<AiBaseFrameCapture> {
  if (!renderer || !scene || !camera) {
    throw new Error("3D 视图尚未就绪，无法截取底图");
  }
  return captureSceneAiBaseFrame({
    renderer,
    scene,
    camera,
    furnitureGroup,
    selectionGroup,
    structureGroup,
    waitForModelsReady,
    onRestoreViewport(width, height, pixelRatio) {
      composer?.setPixelRatio(pixelRatio);
      composer?.setSize(width, height);
      gtaoPass?.setSize(width, height);
    },
    ...options,
  });
}

defineExpose({
  waitForModelsReady,
  setCameraPose,
  resetCamera,
  captureAiBaseFrame,
});
</script>

<style scoped>
.scene-3d-shell {
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 0;
  overflow: hidden;
  background: #e6e2da;
}

.scene-3d-shell.showcase {
  background: none;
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

@media (max-width: 767px), (pointer: coarse) {
  .camera-btn {
    min-height: 34px;
  }

  .scene-3d-shell .scene-3d-hint {
    display: none;
  }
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
