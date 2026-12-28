/// <reference path="./three.d.ts" />
import * as THREE from "three";
import { catalogData } from "@tonycc/plan-editor";

export const AI_BASE_FRAME_WIDTH = 1280;
export const AI_BASE_FRAME_HEIGHT = 960;
export const AI_BASE_FRAME_ASPECT = AI_BASE_FRAME_WIDTH / AI_BASE_FRAME_HEIGHT;
export const AI_BASE_FRAME_QUALITY = 0.88;
export const AI_BASE_FRAME_MAX_BYTES = 1_048_576;
export const CLAY_COLOR_HEX = 0xd8d5ce;
export const MAX_CLAY_CATEGORIES = 20;

const MIN_PROJECTED_SCREEN_AREA = 0.0025;
const FALLBACK_QUALITIES = [0.88, 0.82, 0.74, 0.65];

export interface AiBaseFrameCapture {
  blob: Blob;
  dataUrl: string;
  previewBlob: Blob;
  previewDataUrl: string;
  width: number;
  height: number;
  byteLength: number;
  clayCategories: string[];
}

export interface CaptureAiBaseFrameParams {
  renderer: THREE.WebGLRenderer;
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  furnitureGroup: THREE.Group | null;
  selectionGroup: THREE.Group | null;
  structureGroup?: THREE.Group | null;
  waitForModelsReady?: () => Promise<void>;
  onRestoreViewport?: (width: number, height: number, pixelRatio: number) => void;
  width?: number;
  height?: number;
  quality?: number;
  maxBytes?: number;
}

const CATALOG_CATEGORIES = catalogData.categories as Record<string, { label?: string } | undefined>;

export function resolveCategoryChineseLabel(categoryId: unknown, fallbackLabel?: unknown): string | null {
  if (typeof fallbackLabel === "string" && fallbackLabel.trim()) return fallbackLabel.trim();
  if (typeof categoryId === "string" && categoryId.trim()) {
    const entry = CATALOG_CATEGORIES[categoryId.trim()];
    if (entry?.label) return entry.label;
    return categoryId.trim();
  }
  return null;
}

/** 估算包围盒在当前相机 NDC 空间中的可见投影面积占比（0..1）。 */
function projectedScreenArea(box: THREE.Box3, camera: THREE.PerspectiveCamera): number {
  const corners = [
    new THREE.Vector3(box.min.x, box.min.y, box.min.z),
    new THREE.Vector3(box.min.x, box.min.y, box.max.z),
    new THREE.Vector3(box.min.x, box.max.y, box.min.z),
    new THREE.Vector3(box.min.x, box.max.y, box.max.z),
    new THREE.Vector3(box.max.x, box.min.y, box.min.z),
    new THREE.Vector3(box.max.x, box.min.y, box.max.z),
    new THREE.Vector3(box.max.x, box.max.y, box.min.z),
    new THREE.Vector3(box.max.x, box.max.y, box.max.z),
  ];

  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  let anyInFront = false;

  for (const c of corners) {
    c.project(camera);
    if (c.z >= -1 && c.z <= 1) anyInFront = true;
    minX = Math.min(minX, c.x);
    maxX = Math.max(maxX, c.x);
    minY = Math.min(minY, c.y);
    maxY = Math.max(maxY, c.y);
  }
  if (!anyInFront) return 0;

  const clampedMinX = Math.max(-1, minX);
  const clampedMaxX = Math.min(1, maxX);
  const clampedMinY = Math.max(-1, minY);
  const clampedMaxY = Math.min(1, maxY);
  if (clampedMaxX <= clampedMinX || clampedMaxY <= clampedMinY) return 0;

  return ((clampedMaxX - clampedMinX) * (clampedMaxY - clampedMinY)) / 4;
}

function isOpaqueMaterial(material: THREE.Material | THREE.Material[]): boolean {
  const list = Array.isArray(material) ? material : [material];
  return list.some((mat) => !mat.transparent || mat.opacity >= 0.9);
}

/** 收集建筑结构组中用于遮挡判定的不透明实体墙/结构网格（排除地板与透明玻璃）。 */
function collectOpaqueOccluders(structureGroup: THREE.Group | null | undefined): THREE.Mesh[] {
  if (!structureGroup) return [];
  structureGroup.updateMatrixWorld(true);
  const meshes: THREE.Mesh[] = [];
  structureGroup.traverse((child) => {
    if (!(child instanceof THREE.Mesh)) return;
    if (!child.visible) return;
    if (child.userData.isFloor || child.userData.ignorePick) return;
    if (!isOpaqueMaterial(child.material)) return;
    meshes.push(child);
  });
  return meshes;
}

/** 判断包围盒是否至少有一个视锥内采样点未被墙体遮挡（剔除隔墙相邻房间家具）。 */
function isBoxVisibleThroughOccluders(
  box: THREE.Box3,
  camera: THREE.PerspectiveCamera,
  cameraPos: THREE.Vector3,
  occluders: THREE.Mesh[],
  raycaster: THREE.Raycaster,
): boolean {
  if (occluders.length === 0) return true;

  const center = new THREE.Vector3();
  box.getCenter(center);

  const samplePoints: THREE.Vector3[] = [center];
  const inset = 0.15;
  for (const x of [box.min.x, box.max.x]) {
    for (const y of [box.min.y, box.max.y]) {
      for (const z of [box.min.z, box.max.z]) {
        const pt = new THREE.Vector3(x, y, z).lerp(center, inset);
        samplePoints.push(pt);
      }
    }
  }

  const ndc = new THREE.Vector3();
  const dir = new THREE.Vector3();
  const wallClearanceMeters = 0.08;

  for (const pt of samplePoints) {
    ndc.copy(pt).project(camera);
    if (ndc.z < -1 || ndc.z > 1 || ndc.x < -1 || ndc.x > 1 || ndc.y < -1 || ndc.y > 1) {
      continue;
    }
    dir.subVectors(pt, cameraPos);
    const dist = dir.length();
    if (dist <= wallClearanceMeters) return true;

    raycaster.set(cameraPos, dir.divideScalar(dist));
    raycaster.near = 0.02;
    raycaster.far = dist - wallClearanceMeters;
    const hits = raycaster.intersectObjects(occluders, false);
    if (hits.length === 0) {
      return true;
    }
  }
  return false;
}

/**
 * 使用相机视锥体 + 墙体遮挡射线检测筛选当前画面内真实可见的程序化素模家具类别（中文去重，最多 20 项）。
 * 真实 .glb 家具（userData.isRealGlb === true）保留原材质贴图，不进入素模清单；
 * 隔着实墙的相邻房间家具会被遮挡剔除，避免误写入 AI 生图提示词。
 */
export function extractVisibleClayCategories(
  furnitureGroup: THREE.Group | null,
  camera: THREE.PerspectiveCamera,
  maxCount = MAX_CLAY_CATEGORIES,
  structureGroup?: THREE.Group | null,
): string[] {
  if (!furnitureGroup) return [];
  camera.updateMatrixWorld(true);
  camera.updateProjectionMatrix();

  const projScreenMatrix = new THREE.Matrix4().multiplyMatrices(
    camera.projectionMatrix,
    camera.matrixWorldInverse,
  );
  const frustum = new THREE.Frustum().setFromProjectionMatrix(projScreenMatrix);
  const occluders = collectOpaqueOccluders(structureGroup);
  const cameraPos = new THREE.Vector3();
  camera.getWorldPosition(cameraPos);
  const raycaster = new THREE.Raycaster();
  const scored: { label: string; area: number }[] = [];

  for (const node of furnitureGroup.children) {
    if (!node.visible) continue;
    if (node.userData.isRealGlb === true) continue;
    const label = resolveCategoryChineseLabel(node.userData.categoryId, node.userData.categoryLabel);
    if (!label) continue;

    node.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(node);
    if (!Number.isFinite(box.min.x) || !Number.isFinite(box.max.x)) continue;
    if (!frustum.intersectsBox(box)) continue;

    const area = projectedScreenArea(box, camera);
    if (area < MIN_PROJECTED_SCREEN_AREA) continue;
    if (!isBoxVisibleThroughOccluders(box, camera, cameraPos, occluders, raycaster)) continue;
    scored.push({ label, area });
  }

  scored.sort((a, b) => b.area - a.area);
  const result: string[] = [];
  const seen = new Set<string>();
  for (const item of scored) {
    if (seen.has(item.label)) continue;
    seen.add(item.label);
    result.push(item.label);
    if (result.length >= maxCount) break;
  }
  return result;
}

function dataUrlToBlob(dataUrl: string): Blob {
  const comma = dataUrl.indexOf(",");
  const header = comma >= 0 ? dataUrl.slice(0, comma) : "data:image/jpeg;base64";
  const base64 = comma >= 0 ? dataUrl.slice(comma + 1) : "";
  const mimeMatch = header.match(/data:([^;]+)/);
  const mime = mimeMatch ? mimeMatch[1] : "image/jpeg";
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return new Blob([bytes], { type: mime });
}

function encodeJpegWithinLimit(
  canvas: HTMLCanvasElement,
  initialQuality: number,
  maxBytes: number,
): { blob: Blob; dataUrl: string } {
  const qualities = [initialQuality, ...FALLBACK_QUALITIES.filter((q) => q < initialQuality)];
  let lastDataUrl = "";
  let lastBlob = new Blob([], { type: "image/jpeg" });

  for (const q of qualities) {
    lastDataUrl = canvas.toDataURL("image/jpeg", q);
    lastBlob = dataUrlToBlob(lastDataUrl);
    if (lastBlob.size <= maxBytes) {
      return { blob: lastBlob, dataUrl: lastDataUrl };
    }
  }
  return { blob: lastBlob, dataUrl: lastDataUrl };
}

/**
 * 离屏导出 AI 出图专用 4:3 同源 3D 底图：
 * 1. 等待所有绑定真实 .glb 的模型挂载就绪；
 * 2. 临时隐藏 selectionGroup（选中高亮、墙面框选等辅助图形）；
 * 3. 程序化占位家具临时切换为暖灰石膏素模（Clay #d8d5ce），真实 .glb 与墙地面材质原样保留；
 * 4. 提取视锥内可见素模家具中文类别列表；
 * 5. 以 1280×960 JPEG (quality=0.88, ≤1MB) 导出并在 finally 中无痕恢复原视口。
 */
export async function captureSceneAiBaseFrame(
  params: CaptureAiBaseFrameParams,
): Promise<AiBaseFrameCapture> {
  const width = params.width ?? AI_BASE_FRAME_WIDTH;
  const height = params.height ?? AI_BASE_FRAME_HEIGHT;
  const quality = params.quality ?? AI_BASE_FRAME_QUALITY;
  const maxBytes = params.maxBytes ?? AI_BASE_FRAME_MAX_BYTES;

  if (params.waitForModelsReady) {
    await params.waitForModelsReady();
  }

  const { renderer, scene, camera, furnitureGroup, selectionGroup, structureGroup } = params;
  const prevSize = new THREE.Vector2();
  renderer.getSize(prevSize);
  const prevPixelRatio = renderer.getPixelRatio();
  const prevAspect = camera.aspect;
  const prevSelectionVisible = selectionGroup ? selectionGroup.visible : true;

  const clayMaterial = new THREE.MeshStandardMaterial({
    color: CLAY_COLOR_HEX,
    roughness: 0.85,
    metalness: 0.0,
  });
  const savedMaterials: { mesh: THREE.Mesh; material: THREE.Material | THREE.Material[] }[] = [];

  try {
    if (selectionGroup) selectionGroup.visible = false;

    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    camera.updateMatrixWorld(true);

    const clayCategories = extractVisibleClayCategories(
      furnitureGroup,
      camera,
      MAX_CLAY_CATEGORIES,
      structureGroup,
    );

    renderer.setPixelRatio(1);
    renderer.setSize(width, height);

    // 1. 先截取 3D 实时取景彩色原图（保留所有家具原材质，用于前端「对比 3D」展示）
    renderer.render(scene, camera);
    const { blob: previewBlob, dataUrl: previewDataUrl } = encodeJpegWithinLimit(
      renderer.domElement,
      quality,
      maxBytes,
    );

    // 2. 再将程序化占位家具临时替换为暖灰石膏素模（Clay #d8d5ce）截取 AI 生图底图
    if (furnitureGroup) {
      for (const node of furnitureGroup.children) {
        if (node.userData.isRealGlb === true) continue;
        node.traverse((child) => {
          if (child instanceof THREE.Mesh && !child.userData.ignorePick) {
            savedMaterials.push({ mesh: child, material: child.material });
            child.material = clayMaterial;
          }
        });
      }
    }

    renderer.render(scene, camera);
    const { blob, dataUrl } = encodeJpegWithinLimit(renderer.domElement, quality, maxBytes);

    return {
      blob,
      dataUrl,
      previewBlob,
      previewDataUrl,
      width,
      height,
      byteLength: blob.size,
      clayCategories,
    };
  } finally {
    for (const entry of savedMaterials) {
      entry.mesh.material = entry.material;
    }
    clayMaterial.dispose();

    if (selectionGroup) selectionGroup.visible = prevSelectionVisible;

    camera.aspect = prevAspect;
    camera.updateProjectionMatrix();
    renderer.setPixelRatio(prevPixelRatio);
    renderer.setSize(Math.max(1, prevSize.x), Math.max(1, prevSize.y));
    params.onRestoreViewport?.(Math.max(1, prevSize.x), Math.max(1, prevSize.y), prevPixelRatio);
    renderer.render(scene, camera);
  }
}
