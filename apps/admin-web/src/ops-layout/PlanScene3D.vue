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
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { glbForwardAlignmentY, type FurnitureNode3D, type PlanScene3DData } from "./planScene3d";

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
    if (obj instanceof THREE.Mesh || obj instanceof THREE.LineSegments) {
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
  const dist = Math.max(4.5, radius * 1.9);
  camera.position.set(center.x + dist * 0.65, dist * 0.82, center.z + dist * 0.72);
  controls.target.set(center.x, 0.35, center.z);
  controls.update();
}

function applyTopView() {
  if (!camera || !controls) return;
  const { center, radius } = props.sceneData.bounds;
  const dist = Math.max(5.5, radius * 2.15);
  camera.position.set(center.x, dist, center.z + 0.01);
  controls.target.set(center.x, 0, center.z);
  controls.update();
}

function resetCamera() {
  applyBirdView();
}

function buildStructure() {
  if (!structureGroup) return;
  clearGroup(structureGroup);

  const data = props.sceneData;

  // 1. 房间地面
  for (const room of data.rooms) {
    const floorMat = new THREE.MeshStandardMaterial({
      color: room.color,
      roughness: room.material === "tile" ? 0.55 : 0.82,
      metalness: 0.04,
      side: THREE.DoubleSide,
    });
    for (const poly of room.polygons) {
      if (poly.outer.length < 3) continue;
      const shape = new THREE.Shape(poly.outer.map(([x, y]) => new THREE.Vector2(x, y)));
      for (const hole of poly.holes) {
        if (hole.length < 3) continue;
        shape.holes.push(new THREE.Path(hole.map(([x, y]) => new THREE.Vector2(x, y))));
      }
      const geom = new THREE.ShapeGeometry(shape);
      const mesh = new THREE.Mesh(geom, floorMat.clone());
      mesh.rotation.x = -Math.PI / 2;
      mesh.position.y = 0.002;
      mesh.receiveShadow = true;
      structureGroup.add(mesh);
    }
    floorMat.dispose();
  }

  // 2. 实体墙体
  for (const wall of data.wallBoxes) {
    const geom = new THREE.BoxGeometry(wall.length, wall.height, wall.thickness);
    const wallColor = wall.structure === "load_bearing" ? 0xe7e3dc : 0xf4f2ed;
    const mat = new THREE.MeshStandardMaterial({
      color: wallColor,
      roughness: 0.9,
      metalness: 0.02,
    });
    const mesh = new THREE.Mesh(geom, mat);
    mesh.position.set(wall.center.x, wall.center.y, wall.center.z);
    mesh.rotation.y = wall.rotationY;
    mesh.castShadow = true;
    mesh.receiveShadow = true;

    const edges = new THREE.LineSegments(
      new THREE.EdgesGeometry(geom),
      new THREE.LineBasicMaterial({ color: 0xcbc5ba, transparent: true, opacity: 0.55 }),
    );
    mesh.add(edges);
    structureGroup.add(mesh);
  }

  // 3. 门窗视觉示意
  for (const op of data.openings) {
    if (op.kind === "window") {
      const glassGeom = new THREE.BoxGeometry(op.width, op.height, Math.min(0.03, op.thickness * 0.25));
      const glassMat = new THREE.MeshPhysicalMaterial({
        color: 0xaed4e8,
        transparent: true,
        opacity: 0.35,
        roughness: 0.15,
        metalness: 0.05,
      });
      const glass = new THREE.Mesh(glassGeom, glassMat);
      glass.position.set(op.center.x, op.center.y, op.center.z);
      glass.rotation.y = op.rotationY;

      const frameEdges = new THREE.LineSegments(
        new THREE.EdgesGeometry(new THREE.BoxGeometry(op.width, op.height, op.thickness * 0.45)),
        new THREE.LineBasicMaterial({ color: 0x7c8f99 }),
      );
      glass.add(frameEdges);
      structureGroup.add(glass);
    } else if (op.kind === "swing_door" || op.kind === "sliding_door") {
      const frameEdges = new THREE.LineSegments(
        new THREE.EdgesGeometry(new THREE.BoxGeometry(op.width, op.height, op.thickness * 0.65)),
        new THREE.LineBasicMaterial({ color: 0x9e8468, transparent: true, opacity: 0.75 }),
      );
      frameEdges.position.set(op.center.x, op.center.y, op.center.z);
      frameEdges.rotation.y = op.rotationY;
      structureGroup.add(frameEdges);
    }
  }
}

function createPlaceholderFurniture(item: FurnitureNode3D): THREE.Group {
  const holder = new THREE.Group();
  const bodyGeom = new THREE.BoxGeometry(item.width, item.height, item.depth);
  const bodyMat = new THREE.MeshStandardMaterial({
    color: item.color,
    roughness: 0.72,
    metalness: 0.05,
  });
  const bodyMesh = new THREE.Mesh(bodyGeom, bodyMat);
  bodyMesh.position.y = item.height / 2;
  bodyMesh.castShadow = true;
  bodyMesh.receiveShadow = true;
  bodyMesh.userData.furnitureId = item.id;
  holder.add(bodyMesh);

  const edgeLines = new THREE.LineSegments(
    new THREE.EdgesGeometry(bodyGeom),
    new THREE.LineBasicMaterial({
      color: item.isOutside ? 0xd14343 : 0x5d574f,
      transparent: true,
      opacity: item.isOutside ? 0.9 : 0.45,
    }),
  );
  edgeLines.position.y = item.height / 2;
  holder.add(edgeLines);

  // 顶部朝向标识条（便于核对与 2D 朝向一致）
  const markerWidth = Math.max(0.08, item.width * 0.42);
  const markerDepth = Math.max(0.04, Math.min(0.12, item.depth * 0.14));
  const markerGeom = new THREE.BoxGeometry(markerWidth, 0.014, markerDepth);
  const markerMat = new THREE.MeshStandardMaterial({
    color: 0xffffff,
    roughness: 0.6,
    transparent: true,
    opacity: 0.65,
  });
  const marker = new THREE.Mesh(markerGeom, markerMat);
  marker.position.set(0, item.height + 0.008, -item.depth / 2 + markerDepth * 0.7);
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
    new THREE.LineBasicMaterial({ color: 0x0f766e }),
  );
  wire.position.set(target.position.x, target.height / 2 + pad / 2, target.position.z);
  wire.rotation.y = target.rotationY;
  selectionGroup.add(wire);

  // 底部选中光环
  const ringGeom = new THREE.PlaneGeometry(target.width + 0.14, target.depth + 0.14);
  const ringMat = new THREE.MeshBasicMaterial({
    color: 0x14b8a6,
    transparent: true,
    opacity: 0.22,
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
  renderer.toneMappingExposure = 1.05;

  const width = Math.max(1, el.clientWidth);
  const height = Math.max(1, el.clientHeight);
  renderer.setSize(width, height);
  renderer.domElement.className = "scene-3d-canvas";
  el.appendChild(renderer.domElement);

  scene = new THREE.Scene();
  scene.background = new THREE.Color(0xf4f2ee);

  camera = new THREE.PerspectiveCamera(42, width / height, 0.1, 120);

  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.maxPolarAngle = Math.PI / 2 - 0.04;
  controls.minDistance = 1.5;
  controls.maxDistance = 45;

  // 光照系统
  const hemiLight = new THREE.HemisphereLight(0xffffff, 0xd8cfc2, 1.05);
  scene.add(hemiLight);

  const dirLight = new THREE.DirectionalLight(0xfffaf2, 1.15);
  dirLight.position.set(8, 14, 9);
  dirLight.castShadow = true;
  scene.add(dirLight);

  const fillLight = new THREE.DirectionalLight(0xeef5ff, 0.45);
  fillLight.position.set(-9, 8, -7);
  scene.add(fillLight);

  // 辅助底网格
  const grid = new THREE.GridHelper(32, 32, 0xd8d2c7, 0xe7e3db);
  grid.position.y = -0.002;
  scene.add(grid);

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
  background: #f4f2ee;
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
  background: rgba(255, 255, 255, 0.92);
  border: 1px solid var(--color-border);
  border-radius: 10px;
  box-shadow: 0 4px 14px rgba(15, 23, 42, 0.08);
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
  background: rgba(255, 255, 255, 0.88);
  border: 1px solid var(--color-border);
  border-radius: 999px;
}
</style>
