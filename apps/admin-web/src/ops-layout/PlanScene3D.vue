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
        左键旋转 · 右键平移 · 滚轮缩放 · 点击家具选中换款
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
import {
  glbForwardAlignmentY,
  type FurnitureNode3D,
  type OpeningVisual3D,
  type PlanScene3DData,
} from "./planScene3d";
import { createFloorTextureSet, type FloorTextureSet } from "./planScene3dTextures";

defineOptions({ name: "PlanScene3D" });

const props = defineProps<{
  sceneData: PlanScene3DData;
  selectedId: string | null;
}>();

const emit = defineEmits<{
  select: [id: string | null];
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
let scene: THREE.Scene | null = null;
let camera: THREE.PerspectiveCamera | null = null;
let controls: OrbitControls | null = null;
let pmremGenerator: THREE.PMREMGenerator | null = null;
let envRenderTarget: { texture: THREE.Texture; dispose(): void } | null = null;
let floorTextures: FloorTextureSet | null = null;
let structureGroup: THREE.Group | null = null;
let furnitureGroup: THREE.Group | null = null;
let selectionGroup: THREE.Group | null = null;
let resizeObserver: ResizeObserver | null = null;
let animFrameId = 0;
let rebuildVersion = 0;
let hasInitializedCamera = false;

const raycaster = new THREE.Raycaster();
const pointerNdc = new THREE.Vector2();
let pointerDownPos: { x: number; y: number } | null = null;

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

  // 开启约 72° 的浅原木色门扇 + 地面 1/4 弧线轨迹
  const leafWidth = Math.max(0.4, op.width - jambW * 2);
  const leafHeight = Math.max(1.2, op.height - jambW);
  const hingeAtEnd = op.hinge === "end";
  const hingeX = hingeAtEnd ? leafWidth / 2 : -leafWidth / 2;
  const swingDir = op.swingSide === "right" ? 1 : -1;
  const openAngle = (72 * Math.PI) / 180;

  const leafPivot = new THREE.Group();
  leafPivot.position.set(hingeX, -jambW / 2, 0);
  leafPivot.rotation.y = hingeAtEnd ? swingDir * openAngle : -swingDir * openAngle;

  const leafMesh = new THREE.Mesh(
    new THREE.BoxGeometry(leafWidth, leafHeight, 0.036),
    new THREE.MeshStandardMaterial({ color: 0xd8c3a8, roughness: 0.68, metalness: 0.02 }),
  );
  leafMesh.position.x = hingeAtEnd ? -leafWidth / 2 : leafWidth / 2;
  leafMesh.castShadow = true;
  leafMesh.receiveShadow = true;
  leafPivot.add(leafMesh);
  group.add(leafPivot);

  // 地面柔和开门弧线
  const arcPoints: THREE.Vector3[] = [];
  const floorY = -op.height / 2 + 0.012;
  const segments = 20;
  for (let i = 0; i <= segments; i += 1) {
    const t = (i / segments) * openAngle;
    const dx = hingeAtEnd ? -Math.cos(t) * leafWidth : Math.cos(t) * leafWidth;
    const dz = swingDir * Math.sin(t) * leafWidth;
    arcPoints.push(new THREE.Vector3(hingeX + dx, floorY, dz));
  }
  const arcGeom = new THREE.BufferGeometry().setFromPoints(arcPoints);
  const arcLine = new THREE.Line(
    arcGeom,
    new THREE.LineBasicMaterial({ color: 0x999287, transparent: true, opacity: 0.52 }),
  );
  group.add(arcLine);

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

function buildStructure() {
  if (!structureGroup) return;
  clearGroup(structureGroup);

  const data = props.sceneData;

  // 1. 房间地面（按房间类型铺设程序化木地板 / 柔光米白大砖 / 浅灰厨卫砖）
  for (const room of data.rooms) {
    const map =
      room.material === "wood"
        ? floorTextures?.wood ?? null
        : room.material === "tile"
          ? floorTextures?.tile ?? null
          : floorTextures?.default ?? null;

    const roughness = room.material === "tile" ? 0.58 : room.material === "wood" ? 0.7 : 0.52;
    const baseColor = map ? 0xffffff : room.color;

    for (const poly of room.polygons) {
      if (poly.outer.length < 3) continue;
      const shape = new THREE.Shape(poly.outer.map(([x, y]) => new THREE.Vector2(x, y)));
      for (const hole of poly.holes) {
        if (hole.length < 3) continue;
        shape.holes.push(new THREE.Path(hole.map(([x, y]) => new THREE.Vector2(x, y))));
      }
      const geom = new THREE.ShapeGeometry(shape);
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
      structureGroup.add(mesh);
    }
  }

  // 2. 双色建筑剖面墙体：顶面沉稳建筑深灰 (#73787e)，立面暖白墙漆 (#ebe7df)，墙脚带柔和阴角条
  for (const wall of data.wallBoxes) {
    const geom = new THREE.BoxGeometry(wall.length, wall.height, wall.thickness);
    const capColor = wall.structure === "load_bearing" ? 0x6f747a : 0x7e8389;
    const sideMat = new THREE.MeshStandardMaterial({
      color: 0xebe7df,
      roughness: 0.9,
      metalness: 0.0,
    });
    const capMat = new THREE.MeshStandardMaterial({
      color: capColor,
      roughness: 0.96,
      metalness: 0.0,
    });
    const bottomMat = new THREE.MeshStandardMaterial({
      color: 0xd5d0c7,
      roughness: 0.95,
      metalness: 0.0,
    });
    // BoxGeometry 面顺序：[+X, -X, +Y(顶), -Y(底), +Z, -Z]
    const materials = [
      sideMat,
      sideMat.clone(),
      capMat,
      bottomMat,
      sideMat.clone(),
      sideMat.clone(),
    ];
    const mesh = new THREE.Mesh(geom, materials);
    mesh.position.set(wall.center.x, wall.center.y, wall.center.z);
    mesh.rotation.y = wall.rotationY;
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    structureGroup.add(mesh);

    // 落地墙底阴角踢脚线（增强墙与地面交界处的立体纵深感）
    if (wall.center.y - wall.height / 2 <= 0.05) {
      const skirtH = 0.08;
      const skirtMesh = new THREE.Mesh(
        new THREE.BoxGeometry(wall.length + 0.004, skirtH, wall.thickness + 0.012),
        new THREE.MeshStandardMaterial({ color: 0xcbc5ba, roughness: 0.92, metalness: 0.0 }),
      );
      skirtMesh.position.set(wall.center.x, skirtH / 2 + 0.002, wall.center.z);
      skirtMesh.rotation.y = wall.rotationY;
      structureGroup.add(skirtMesh);
    }
  }

  // 整栋户型底部柔和外投影（对标参考图纯白画纸上的建筑模型悬浮影）
  if (floorTextures?.contactGlow) {
    const spanX = Math.max(4, data.bounds.maxX - data.bounds.minX) * 1.22;
    const spanZ = Math.max(4, data.bounds.maxZ - data.bounds.minZ) * 1.22;
    const houseGlow = new THREE.Mesh(
      new THREE.PlaneGeometry(spanX, spanZ),
      new THREE.MeshBasicMaterial({
        map: floorTextures.contactGlow,
        transparent: true,
        opacity: 0.42,
        depthWrite: false,
      }),
    );
    houseGlow.rotation.x = -Math.PI / 2;
    houseGlow.position.set(data.bounds.center.x + 0.35, -0.001, data.bounds.center.z + 0.45);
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

function createPlaceholderFurniture(item: FurnitureNode3D): THREE.Group {
  const holder = new THREE.Group();
  const bodyGeom = new THREE.BoxGeometry(item.width, item.height, item.depth);
  // 柔和暖灰/原木哑光白模，融入建筑风格不突兀
  const bodyMat = new THREE.MeshStandardMaterial({
    color: item.isOutside ? 0xe5a1a1 : item.color,
    roughness: 0.78,
    metalness: 0.02,
  });
  const bodyMesh = new THREE.Mesh(bodyGeom, bodyMat);
  bodyMesh.position.y = item.height / 2;
  bodyMesh.castShadow = true;
  bodyMesh.receiveShadow = true;
  bodyMesh.userData.furnitureId = item.id;
  holder.add(bodyMesh);

  // 顶部柔和前向标识条（便于核对与 2D 朝向一致）
  const markerWidth = Math.max(0.08, item.width * 0.36);
  const markerDepth = Math.max(0.035, Math.min(0.09, item.depth * 0.11));
  const markerGeom = new THREE.BoxGeometry(markerWidth, 0.01, markerDepth);
  const markerMat = new THREE.MeshStandardMaterial({
    color: 0xffffff,
    roughness: 0.7,
    transparent: true,
    opacity: 0.55,
  });
  const marker = new THREE.Mesh(markerGeom, markerMat);
  marker.position.set(0, item.height + 0.006, -item.depth / 2 + markerDepth * 0.8);
  marker.userData.furnitureId = item.id;
  holder.add(marker);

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

function buildFurniture() {
  if (!furnitureGroup) return;
  clearGroup(furnitureGroup);
  rebuildVersion += 1;
  const currentVersion = rebuildVersion;

  for (const item of props.sceneData.furniture) {
    const node = new THREE.Group();
    node.position.set(item.position.x, item.position.y, item.position.z);
    node.rotation.y = item.rotationY;
    node.userData.furnitureId = item.id;

    const placeholder = createPlaceholderFurniture(item);
    node.add(placeholder);

    // 家具底部柔和贴地接触投影（消除悬浮感，增强体积立体感）
    if (floorTextures?.contactGlow && item.categoryId !== "rug") {
      const contactPlane = new THREE.Mesh(
        new THREE.PlaneGeometry(item.width * 1.18, item.depth * 1.18),
        new THREE.MeshBasicMaterial({
          map: floorTextures.contactGlow,
          transparent: true,
          opacity: 0.65,
          depthWrite: false,
        }),
      );
      contactPlane.rotation.x = -Math.PI / 2;
      contactPlane.position.set(0.04, 0.004, 0.05);
      node.add(contactPlane);
    }

    furnitureGroup.add(node);

    if (item.modelGlbUrl) {
      loadGlbTemplate(item.modelGlbUrl)
        .then((template) => {
          if (currentVersion !== rebuildVersion || !furnitureGroup) return;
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
  if (!props.selectedId) return;

  const target = props.sceneData.furniture.find((item) => item.id === props.selectedId);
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
  wire.position.set(target.position.x, target.height / 2 + pad / 2, target.position.z);
  wire.rotation.y = target.rotationY;
  selectionGroup.add(wire);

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

function onPointerDown(event: PointerEvent) {
  if (event.button !== 0) return;
  pointerDownPos = { x: event.clientX, y: event.clientY };
}

function onPointerUp(event: PointerEvent) {
  if (event.button !== 0 || !pointerDownPos || !renderer || !camera || !furnitureGroup) {
    pointerDownPos = null;
    return;
  }
  const moved = Math.hypot(event.clientX - pointerDownPos.x, event.clientY - pointerDownPos.y);
  pointerDownPos = null;
  if (moved > 5) return;

  const rect = renderer.domElement.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return;
  pointerNdc.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
  pointerNdc.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;

  raycaster.setFromCamera(pointerNdc, camera);
  const hits = raycaster.intersectObjects(furnitureGroup.children, true);
  const hitId = hits.length > 0 ? resolveFurnitureId(hits[0].object) : null;
  emit("select", hitId);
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
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 0.88;

  const width = Math.max(1, el.clientWidth);
  const height = Math.max(1, el.clientHeight);
  renderer.setSize(width, height);
  renderer.domElement.className = "scene-3d-canvas";
  el.appendChild(renderer.domElement);

  scene = new THREE.Scene();
  scene.background = new THREE.Color(0xffffff);

  // 低强度工作室环境反射，保留金属/布艺质感但不洗白墙面明暗对比
  try {
    pmremGenerator = new THREE.PMREMGenerator(renderer);
    const roomEnv = new RoomEnvironment();
    envRenderTarget = pmremGenerator.fromScene(roomEnv, 0.04);
    scene.environment = envRenderTarget.texture;
    (scene as unknown as { environmentIntensity?: number }).environmentIntensity = 0.28;
    roomEnv.dispose();
  } catch {
    // 环境贴图初始化失败时优雅回退到基础灯光
  }

  floorTextures = createFloorTextureSet();

  camera = new THREE.PerspectiveCamera(32, width / height, 0.1, 150);

  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.maxPolarAngle = Math.PI / 2 - 0.04;
  controls.minDistance = 2.0;
  controls.maxDistance = 60;

  // 强方向对比建筑主光 + 低漫射环境光（避免过曝，拉出墙体转角立体明暗）
  const hemiLight = new THREE.HemisphereLight(0xfcfbf7, 0xb8b0a3, 0.42);
  scene.add(hemiLight);

  const keyLight = new THREE.DirectionalLight(0xfff5e6, 1.35);
  keyLight.position.set(11, 19, 12);
  keyLight.castShadow = true;
  scene.add(keyLight);

  const fillLight = new THREE.DirectionalLight(0xdce6f5, 0.2);
  fillLight.position.set(-12, 9, -10);
  scene.add(fillLight);

  // 纯白接影画布底板（替代杂乱网格线）
  const backdropPlane = new THREE.Mesh(
    new THREE.PlaneGeometry(80, 80),
    new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 1, metalness: 0 }),
  );
  backdropPlane.rotation.x = -Math.PI / 2;
  backdropPlane.position.y = -0.004;
  backdropPlane.receiveShadow = true;
  scene.add(backdropPlane);

  structureGroup = new THREE.Group();
  furnitureGroup = new THREE.Group();
  selectionGroup = new THREE.Group();
  scene.add(structureGroup, furnitureGroup, selectionGroup);

  renderer.domElement.addEventListener("pointerdown", onPointerDown);
  renderer.domElement.addEventListener("pointerup", onPointerUp);

  if (typeof ResizeObserver !== "undefined") {
    resizeObserver = new ResizeObserver(() => {
      if (!containerEl.value || !renderer || !camera) return;
      const w = Math.max(1, containerEl.value.clientWidth);
      const h = Math.max(1, containerEl.value.clientHeight);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    });
    resizeObserver.observe(el);
  }

  buildStructure();
  buildFurniture();
  updateSelectionHighlight();
  applyBirdView();
  hasInitializedCamera = true;

  const animate = () => {
    animFrameId = window.requestAnimationFrame(animate);
    controls?.update();
    if (renderer && scene && camera) {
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
    buildFurniture();
    updateSelectionHighlight();
    if (!hasInitializedCamera) {
      applyBirdView();
      hasInitializedCamera = true;
    }
  },
);

watch(
  () => props.selectedId,
  () => {
    updateSelectionHighlight();
  },
);

onMounted(() => {
  initRenderer();
});

onBeforeUnmount(() => {
  rebuildVersion += 1;
  if (animFrameId) {
    window.cancelAnimationFrame(animFrameId);
    animFrameId = 0;
  }
  resizeObserver?.disconnect();
  resizeObserver = null;
  if (renderer?.domElement) {
    renderer.domElement.removeEventListener("pointerdown", onPointerDown);
    renderer.domElement.removeEventListener("pointerup", onPointerUp);
    renderer.domElement.remove();
  }
  controls?.dispose();
  controls = null;
  clearGroup(structureGroup);
  clearGroup(furnitureGroup);
  clearGroup(selectionGroup);
  floorTextures?.dispose();
  floorTextures = null;
  envRenderTarget?.dispose();
  envRenderTarget = null;
  pmremGenerator?.dispose();
  pmremGenerator = null;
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
