import { mount } from "@vue/test-utils";
import * as THREE from "three";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Document } from "@tonycc/plan-editor";
import { buildPlanScene3DData } from "./planScene3d";
import PlanScene3D from "./PlanScene3D.vue";

const controlsInstances: Array<{
  camera: THREE.PerspectiveCamera;
  enabled: boolean;
  enableDamping: boolean;
  dampingFactor: number;
  maxPolarAngle: number;
  minDistance: number;
  maxDistance: number;
  target: THREE.Vector3;
  update: ReturnType<typeof vi.fn>;
  dispose: ReturnType<typeof vi.fn>;
}> = [];

vi.mock("three", async () => {
  const actual = await vi.importActual<typeof import("three")>("three");
  class FakeWebGLRenderer {
    domElement: HTMLCanvasElement;
    shadowMap = { enabled: false, type: 0 };
    outputColorSpace = "";
    toneMapping = 0;
    toneMappingExposure = 1;
    constructor() {
      this.domElement = document.createElement("canvas");
      this.domElement.setPointerCapture = vi.fn();
      this.domElement.getBoundingClientRect = () =>
        ({ left: 0, top: 0, width: 800, height: 600, right: 800, bottom: 600, x: 0, y: 0, toJSON: () => ({}) }) as DOMRect;
    }
    setPixelRatio() {}
    setSize() {}
    render() {}
    dispose() {}
  }
  class FakePMREMGenerator {
    fromScene() {
      return { texture: null, dispose: () => {} };
    }
    dispose() {}
  }
  return {
    ...actual,
    WebGLRenderer: FakeWebGLRenderer,
    PMREMGenerator: FakePMREMGenerator,
  };
});

vi.mock("three/examples/jsm/controls/OrbitControls.js", () => ({
  OrbitControls: class FakeOrbitControls {
    camera: THREE.PerspectiveCamera;
    enabled = true;
    enableDamping = false;
    dampingFactor = 0;
    maxPolarAngle = Math.PI;
    minDistance = 0;
    maxDistance = Infinity;
    target = new THREE.Vector3();
    update = vi.fn();
    dispose = vi.fn();
    constructor(camera: THREE.PerspectiveCamera) {
      this.camera = camera;
      controlsInstances.push(this);
    }
  },
}));

vi.mock("./planScene3dTextures", () => ({
  createFloorTextureSet: () => ({
    wood: new THREE.CanvasTexture(document.createElement("canvas")),
    tile: new THREE.CanvasTexture(document.createElement("canvas")),
    balcony: new THREE.CanvasTexture(document.createElement("canvas")),
    dispose: vi.fn(),
  }),
  createWallTexture: () => null,
}));

function makeSceneDataWithSofa() {
  const doc: Document = {
    schemaVersion: 1,
    catalogVersion: "1",
    generatorVersion: "1",
    name: "测试户型",
    source: { kujialePlanId: "p-1", structureSnapshotId: "s-1" },
    nodes: {
      n1: { x: 0, y: 0 },
      n2: { x: 4000, y: 0 },
      n3: { x: 4000, y: 3000 },
      n4: { x: 0, y: 3000 },
    },
    walls: {
      w1: { a: "n1", b: "n2", thickness: 200, bottom: 0, top: 2800, structure: "load_bearing" },
      w2: { a: "n2", b: "n3", thickness: 120, bottom: 0, top: 2800, structure: "partition" },
      w3: { a: "n3", b: "n4", thickness: 200, bottom: 0, top: 2800, structure: "load_bearing" },
      w4: { a: "n4", b: "n1", thickness: 200, bottom: 0, top: 2800, structure: "load_bearing" },
    },
    openings: {},
    structuralElements: {},
    rooms: {
      r1: {
        name: "客厅",
        type: "living",
        floorMaterialId: "default",
        floorElevation: 0,
        ceilingHeight: 2800,
        anchor: { x: 2000, y: 1500 },
      },
    },
    furniture: {
      "sofa-1": {
        categoryId: "sofa",
        presetId: "sofa-3",
        x: 2000,
        y: 1200,
        rotation: 0,
        width: 2200,
        depth: 900,
        height: 850,
        locked: false,
        origin: "user",
      },
    },
    measurements: {},
  };
  return buildPlanScene3DData(doc);
}

function dispatchPointer(canvas: HTMLCanvasElement, type: "pointerdown" | "pointerup", clientX = 400, clientY = 300) {
  const event = new MouseEvent(type, { bubbles: true, cancelable: true, button: 0, clientX, clientY }) as unknown as PointerEvent;
  Object.defineProperty(event, "isPrimary", { value: true });
  Object.defineProperty(event, "pointerId", { value: 1 });
  Object.defineProperty(event, "pointerType", { value: "mouse" });
  canvas.dispatchEvent(event);
}

describe("PlanScene3D readonly mode", () => {
  let rafSpy: ReturnType<typeof vi.spyOn>;
  let cafSpy: ReturnType<typeof vi.spyOn>;
  let intersectSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    controlsInstances.length = 0;
    rafSpy = vi.spyOn(window, "requestAnimationFrame").mockReturnValue(1);
    cafSpy = vi.spyOn(window, "cancelAnimationFrame").mockImplementation(() => {});
    const fakeHitMesh = new THREE.Mesh();
    fakeHitMesh.userData.furnitureId = "sofa-1";
    intersectSpy = vi.spyOn(THREE.Raycaster.prototype, "intersectObjects").mockImplementation(() => [
      { distance: 3, point: new THREE.Vector3(2, 0.5, 1.2), object: fakeHitMesh } as ReturnType<THREE.Raycaster["intersectObjects"]>[number],
    ]);
  });

  afterEach(() => {
    intersectSpy.mockRestore();
    rafSpy.mockRestore();
    cafSpy.mockRestore();
  });

  it("intercepts furniture pointerdown in editable mode and disables OrbitControls while dragging", () => {
    const wrapper = mount(PlanScene3D, {
      props: {
        sceneData: makeSceneDataWithSofa(),
        selectedId: null,
        selectedWallRoomId: null,
        placing: null,
        moveTarget: () => null,
        placeAt: () => null,
        wallMountAt: () => null,
      },
    });

    const canvas = wrapper.find("canvas").element as HTMLCanvasElement;
    const controls = controlsInstances[controlsInstances.length - 1]!;
    expect(wrapper.find(".scene-3d-hint").text()).toContain("拖动家具移动");

    dispatchPointer(canvas, "pointerdown");
    expect(controls.enabled).toBe(false);
    expect(canvas.setPointerCapture).toHaveBeenCalledWith(1);

    dispatchPointer(canvas, "pointerup");
    expect(controls.enabled).toBe(true);
    expect(wrapper.emitted("select")).toEqual([["sofa-1"]]);

    wrapper.unmount();
  });

  it("lets OrbitControls drag over furniture in readonly mode without disabling controls or emitting edits", () => {
    const wrapper = mount(PlanScene3D, {
      props: {
        sceneData: makeSceneDataWithSofa(),
        selectedId: null,
        selectedWallRoomId: null,
        placing: null,
        moveTarget: () => null,
        placeAt: () => null,
        wallMountAt: () => null,
        readonly: true,
      },
    });

    const canvas = wrapper.find("canvas").element as HTMLCanvasElement;
    const controls = controlsInstances[controlsInstances.length - 1]!;
    expect(wrapper.find(".scene-3d-hint").text()).toBe("左键旋转 · 右键平移 · 滚轮缩放");

    dispatchPointer(canvas, "pointerdown");
    expect(controls.enabled).toBe(true);
    expect(canvas.setPointerCapture).not.toHaveBeenCalled();

    dispatchPointer(canvas, "pointerup");
    expect(controls.enabled).toBe(true);
    expect(wrapper.emitted("select")).toBeUndefined();
    expect(wrapper.emitted("move")).toBeUndefined();

    wrapper.unmount();
  });

  it("cancels an active furniture drag and re-enables OrbitControls when switched to readonly", async () => {
    const wrapper = mount(PlanScene3D, {
      props: {
        sceneData: makeSceneDataWithSofa(),
        selectedId: null,
        selectedWallRoomId: null,
        placing: null,
        moveTarget: () => null,
        placeAt: () => null,
        wallMountAt: () => null,
        readonly: false,
      },
    });

    const canvas = wrapper.find("canvas").element as HTMLCanvasElement;
    const controls = controlsInstances[controlsInstances.length - 1]!;

    dispatchPointer(canvas, "pointerdown");
    expect(controls.enabled).toBe(false);

    await wrapper.setProps({ readonly: true });
    expect(controls.enabled).toBe(true);

    wrapper.unmount();
  });

  it("uses 0.6m minDistance for compact interior rooms and restores default FOV on resetCamera", () => {
    const wrapper = mount(PlanScene3D, {
      props: {
        sceneData: makeSceneDataWithSofa(),
        selectedId: null,
        selectedWallRoomId: null,
        placing: null,
        moveTarget: () => null,
        placeAt: () => null,
        wallMountAt: () => null,
        readonly: true,
      },
    });

    const controls = controlsInstances[controlsInstances.length - 1]!;
    expect(controls.minDistance).toBe(0.6);

    const vm = wrapper.vm as unknown as {
      setCameraPose: (eye: { x: number; y: number; z: number }, target: { x: number; y: number; z: number }, fovV?: number) => void;
      resetCamera: () => void;
    };
    const updateCountBefore = controls.update.mock.calls.length;
    vm.setCameraPose({ x: 0.4, y: 1.35, z: -0.4 }, { x: 1.8, y: 0.88, z: -1.0 }, 72);
    expect(controls.camera.fov).toBe(72);
    expect(controls.update.mock.calls.length).toBeGreaterThan(updateCountBefore);

    vm.resetCamera();
    expect(controls.camera.fov).toBe(32);
    expect(controls.update.mock.calls.length).toBeGreaterThan(updateCountBefore + 1);

    wrapper.unmount();
  });
});
