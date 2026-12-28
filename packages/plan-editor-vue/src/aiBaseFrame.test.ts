import { describe, expect, it, vi } from "vitest";
import * as THREE from "three";
import {
  AI_BASE_FRAME_HEIGHT,
  AI_BASE_FRAME_WIDTH,
  CLAY_COLOR_HEX,
  captureSceneAiBaseFrame,
  extractVisibleClayCategories,
} from "./aiBaseFrame";

function makeBoxNode(
  x: number,
  y: number,
  z: number,
  categoryId: string,
  isRealGlb = false,
): THREE.Group {
  const group = new THREE.Group();
  group.position.set(x, y, z);
  group.userData.categoryId = categoryId;
  group.userData.isRealGlb = isRealGlb;
  const mesh = new THREE.Mesh(
    new THREE.BoxGeometry(1.6, 0.8, 0.9),
    new THREE.MeshStandardMaterial({ color: 0x336699 }),
  );
  group.add(mesh);
  return group;
}

describe("aiBaseFrame", () => {
  it("extracts only visible procedural clay furniture categories and excludes real GLB & behind-camera items", () => {
    const camera = new THREE.PerspectiveCamera(54, 4 / 3, 0.1, 50);
    camera.position.set(0, 1.35, 4);
    camera.lookAt(0, 0.88, 0);

    const furnitureGroup = new THREE.Group();
    furnitureGroup.add(makeBoxNode(0, 0.4, 0, "sofa", false));
    furnitureGroup.add(makeBoxNode(1.2, 0.4, -0.5, "coffee-table", false));
    // Real GLB should NOT be in clayCategories
    furnitureGroup.add(makeBoxNode(-1.0, 0.4, 0, "tv-cabinet", true));
    // Behind camera should NOT be in clayCategories
    furnitureGroup.add(makeBoxNode(0, 0.4, 10, "bed", false));

    const categories = extractVisibleClayCategories(furnitureGroup, camera);
    expect(categories).toContain("沙发");
    expect(categories).toContain("茶几");
    expect(categories).not.toContain("电视柜");
    expect(categories).not.toContain("床");
  });

  it("excludes adjacent-room furniture occluded by opaque walls while keeping visible items behind transparent glass", () => {
    const camera = new THREE.PerspectiveCamera(54, 4 / 3, 0.1, 50);
    camera.position.set(0, 1.35, 4);
    camera.lookAt(0, 0.88, 0);

    const furnitureGroup = new THREE.Group();
    // 可见主卧床
    furnitureGroup.add(makeBoxNode(-0.8, 0.4, 1.2, "bed", false));
    // 隔着实墙的后方洗衣机（在视锥内但被墙完全遮挡）
    furnitureGroup.add(makeBoxNode(0.8, 0.4, -2.5, "washing-machine", false));
    // 隔着透明玻璃门可见的餐桌
    furnitureGroup.add(makeBoxNode(-1.5, 0.4, -2.5, "dining-table", false));

    const structureGroup = new THREE.Group();
    // 实墙：挡住右侧 z = -2.5 的洗衣机
    const solidWall = new THREE.Mesh(
      new THREE.BoxGeometry(3.0, 2.8, 0.2),
      new THREE.MeshStandardMaterial({ color: 0xffffff }),
    );
    solidWall.position.set(1.2, 1.4, -0.5);
    structureGroup.add(solidWall);

    // 透明玻璃门：不应阻挡后方餐桌
    const glassDoor = new THREE.Mesh(
      new THREE.BoxGeometry(2.5, 2.4, 0.05),
      new THREE.MeshStandardMaterial({ color: 0xccddee, transparent: true, opacity: 0.3 }),
    );
    glassDoor.position.set(-1.6, 1.2, -0.5);
    structureGroup.add(glassDoor);

    const categories = extractVisibleClayCategories(furnitureGroup, camera, 20, structureGroup);
    expect(categories).toContain("床");
    expect(categories).toContain("餐桌");
    expect(categories).not.toContain("洗衣机");
  });

  it("swaps procedural furniture to clay during capture, keeps real GLB untouched, hides selectionGroup, and restores everything", async () => {
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(54, 16 / 9, 0.1, 50);
    camera.position.set(0, 1.35, 4);
    camera.lookAt(0, 0.88, 0);

    const furnitureGroup = new THREE.Group();
    const clayNode = makeBoxNode(0, 0.4, 0, "sofa", false);
    const glbNode = makeBoxNode(-1.2, 0.4, 0, "tv-cabinet", true);
    const clayMesh = clayNode.children[0] as THREE.Mesh;
    const glbMesh = glbNode.children[0] as THREE.Mesh;
    const origClayMat = clayMesh.material;
    const origGlbMat = glbMesh.material;
    furnitureGroup.add(clayNode, glbNode);

    const selectionGroup = new THREE.Group();
    selectionGroup.visible = true;
    scene.add(furnitureGroup, selectionGroup);

    let previewWasOriginalMat = false;
    let capturedClayColor: string | null = null;
    let capturedGlbSame = false;
    let capturedSelectionVisible = true;
    let capturedAspect = 0;
    let renderCall = 0;

    const fakeCanvas = {
      toDataURL: vi.fn(() => "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAA=="),
    } as unknown as HTMLCanvasElement;

    const renderer = {
      domElement: fakeCanvas,
      getPixelRatio: vi.fn(() => 2),
      setPixelRatio: vi.fn(),
      getSize: vi.fn((target: THREE.Vector2) => target.set(800, 600)),
      setSize: vi.fn(),
      render: vi.fn(() => {
        renderCall += 1;
        if (renderCall === 1) {
          // 第 1 次渲染：3D 实时取景原图，保留程序化家具原材质
          previewWasOriginalMat = clayMesh.material === origClayMat;
          capturedSelectionVisible = selectionGroup.visible;
          capturedAspect = camera.aspect;
        } else if (renderCall === 2) {
          // 第 2 次渲染：素模底图，程序化家具切为 Clay
          const mat = clayMesh.material as THREE.MeshStandardMaterial & { color?: THREE.Color };
          capturedClayColor = mat.color?.getHexString() ?? "";
          capturedGlbSame = glbMesh.material === origGlbMat;
        }
      }),
    } as unknown as THREE.WebGLRenderer;

    const result = await captureSceneAiBaseFrame({
      renderer,
      scene,
      camera,
      furnitureGroup,
      selectionGroup,
    });

    expect(result.width).toBe(AI_BASE_FRAME_WIDTH);
    expect(result.height).toBe(AI_BASE_FRAME_HEIGHT);
    expect(result.clayCategories).toEqual(["沙发"]);
    expect(result.byteLength).toBeGreaterThan(0);
    expect(result.previewBlob.size).toBeGreaterThan(0);

    // First pass: real-time 3D preview keeps original material; second pass: clay swap
    expect(previewWasOriginalMat).toBe(true);
    expect(capturedClayColor).toBe(CLAY_COLOR_HEX.toString(16));
    expect(capturedGlbSame).toBe(true);
    expect(capturedSelectionVisible).toBe(false);
    expect(capturedAspect).toBeCloseTo(4 / 3, 5);

    // After capture: fully restored
    expect(clayMesh.material).toBe(origClayMat);
    expect(glbMesh.material).toBe(origGlbMat);
    expect(selectionGroup.visible).toBe(true);
    expect(camera.aspect).toBeCloseTo(16 / 9, 5);
  });
});
