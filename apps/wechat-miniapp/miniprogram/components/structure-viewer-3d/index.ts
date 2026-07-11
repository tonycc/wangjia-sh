import { createScopedThreejs } from "threejs-miniprogram";
import type {
  ThreeCamera,
  ThreeGeometry,
  ThreeMaterial,
  ThreeNamespace,
  ThreeObject,
  ThreeRenderer,
} from "threejs-miniprogram";
import {
  clampCanvasScale,
  normalizeCanvasRotation,
  THREE_TOUCH_PITCH_SENSITIVITY,
  TOUCH_ROTATION_SENSITIVITY,
  ViewportGestureController,
} from "../../lib/floorplan/gesture";
import type { ThreeSceneData } from "../../lib/floorplan/three-scene";
import {
  buildStructureModelGroup,
  THREE_CAMERA_HEIGHT,
  THREE_CAMERA_WIDTH,
} from "../../lib/floorplan/three-scene";

const CANVAS_FALLBACK_WIDTH = 610;
const CANVAS_FALLBACK_HEIGHT = 430;

type ThreeRuntime = {
  camera: ThreeCamera;
  geometries: ThreeGeometry[];
  materials: ThreeMaterial[];
  modelGroup: ThreeObject | null;
  renderer: ThreeRenderer;
  scene: ThreeObject;
  three: ThreeNamespace;
};

type StructureViewerState = {
  gesture: ViewportGestureController | null;
  // sceneData 变化后置脏；下次激活或立即（激活中）重建模型组，renderer 与场景复用。
  modelDirty: boolean;
  rotationBaseX: number;
  rotationBaseY: number;
  rotationX: number;
  rotationY: number;
  runtime: ThreeRuntime | null;
};

// 组件实例私有状态（WebGL runtime 等不可序列化对象不放入 data）。
const stateMap = new WeakMap<object, StructureViewerState>();

function getState(component: object): StructureViewerState {
  let state = stateMap.get(component);

  if (!state) {
    state = {
      gesture: null,
      modelDirty: false,
      rotationBaseX: 0,
      rotationBaseY: 0,
      rotationX: 0,
      rotationY: 0,
      runtime: null,
    };
    stateMap.set(component, state);
  }

  return state;
}

function toRadians(degrees: number): number {
  return (degrees * Math.PI) / 180;
}

Component({
  properties: {
    active: {
      type: Boolean,
      value: false,
    },
    // type: null 表示不限类型；sceneData 可能为 null（结构未加载/加载失败）。
    sceneData: {
      type: null,
      value: null as ThreeSceneData | null,
    },
    scale: {
      type: Number,
      value: 1,
    },
  },

  observers: {
    active(next: boolean) {
      if (next) {
        this.renderThreeStructure();
      }
    },

    sceneData() {
      getState(this).modelDirty = true;

      if (this.properties.active) {
        this.renderThreeStructure();
      }
    },

    scale() {
      this.renderFrame();
    },
  },

  lifetimes: {
    attached() {
      const state = getState(this);
      state.gesture = new ViewportGestureController({
        getScale: () => this.properties.scale,
        onPinchScale: (scale) => {
          this.triggerEvent("scalechange", { scale: clampCanvasScale(scale) });
        },
        onRotateBegin: () => {
          state.rotationBaseX = state.rotationX;
          state.rotationBaseY = state.rotationY;
        },
        onRotateMove: (deltaX, deltaY) => {
          this.updateThreeRotation(
            state.rotationBaseX + deltaY * THREE_TOUCH_PITCH_SENSITIVITY,
            state.rotationBaseY + deltaX * TOUCH_ROTATION_SENSITIVITY,
          );
        },
      });

      if (this.properties.active) {
        this.renderThreeStructure();
      }
    },

    detached() {
      getState(this).gesture?.dispose();
      this.disposeRuntime();
      stateMap.delete(this);
    },
  },

  methods: {
    handleViewportTouchStart(event: WechatMiniprogram.TouchEvent) {
      getState(this).gesture?.handleTouchStart(event.touches);
    },

    handleViewportTouchMove(event: WechatMiniprogram.TouchEvent) {
      getState(this).gesture?.handleTouchMove(event.touches);
    },

    handleViewportTouchEnd() {
      getState(this).gesture?.handleTouchEnd();
    },

    updateThreeRotation(rotationX: number, rotationY: number) {
      const state = getState(this);
      state.rotationX = normalizeCanvasRotation(rotationX);
      state.rotationY = normalizeCanvasRotation(rotationY);
      this.renderFrame();
    },

    renderThreeStructure() {
      const state = getState(this);

      if (!this.properties.active) {
        return;
      }

      if (!state.runtime && !this.properties.sceneData) {
        return;
      }

      wx.nextTick(() => {
        if (state.runtime) {
          this.rebuildStructureModel();
          this.renderFrame();
          return;
        }

        this.createSelectorQuery()
          .select("#structure-webgl")
          .fields({ node: true, size: true })
          .exec((results) => {
            const result = results[0] as
              | { height?: number; node?: { height: number; width: number }; width?: number }
              | undefined;
            const canvas = result?.node;

            if (!canvas || state.runtime) {
              return;
            }

            const pixelRatio = wx.getWindowInfo().pixelRatio;
            const canvasWidth = Math.max(1, Math.round(result?.width ?? CANVAS_FALLBACK_WIDTH));
            const canvasHeight = Math.max(1, Math.round(result?.height ?? CANVAS_FALLBACK_HEIGHT));
            canvas.width = Math.round(canvasWidth * pixelRatio);
            canvas.height = Math.round(canvasHeight * pixelRatio);

            const three = createScopedThreejs(canvas);
            const scene = new three.Scene();
            // 视锥按画布实际宽高比适配(contain):模型完整居中且不变形,
            // 任意画布尺寸下都自动利用可用区域
            const aspect = canvasWidth / canvasHeight;
            const baseAspect = THREE_CAMERA_WIDTH / THREE_CAMERA_HEIGHT;
            const halfWidth =
              (aspect < baseAspect ? THREE_CAMERA_WIDTH : THREE_CAMERA_HEIGHT * aspect) / 2;
            const halfHeight = halfWidth / aspect;
            const camera = new three.OrthographicCamera(
              -halfWidth,
              halfWidth,
              halfHeight,
              -halfHeight,
              0.1,
              100,
            );
            // 较陡俯角:能看进室内地板,与主流 3D 户型视角一致;
            // 视点抬至模型体量中心(约半墙高),使模型在画面中垂直居中
            camera.position.set(4.0, 9.15, 4.7);
            camera.lookAt(0, 0.55, 0);

            const renderer = new three.WebGLRenderer({ alpha: true, antialias: true, canvas });
            renderer.setPixelRatio(pixelRatio);
            renderer.setSize(canvasWidth, canvasHeight);
            renderer.setClearColor(0xf7f8fa, 0);

            // 白墙材质:环境光为主 + 主光/补光双向,避免暗面死灰
            scene.add(new three.AmbientLight(0xffffff, 0.82));
            const keyLight = new three.DirectionalLight(0xffffff, 0.45);
            keyLight.position.set(4.5, 9, 5.5);
            scene.add(keyLight);
            const fillLight = new three.DirectionalLight(0xffffff, 0.22);
            fillLight.position.set(-4, 6, -4.5);
            scene.add(fillLight);

            state.runtime = {
              camera,
              geometries: [],
              materials: [],
              modelGroup: null,
              renderer,
              scene,
              three,
            };
            state.modelDirty = true;
            this.rebuildStructureModel();
            this.renderFrame();
          });
      });
    },

    rebuildStructureModel() {
      const state = getState(this);
      const runtime = state.runtime;

      if (!runtime || !state.modelDirty) {
        return;
      }

      if (runtime.modelGroup) {
        runtime.scene.remove(runtime.modelGroup);
        runtime.modelGroup = null;
      }
      this.disposeModelResources();

      const sceneData = this.properties.sceneData as ThreeSceneData | null;

      if (sceneData) {
        const model = buildStructureModelGroup(runtime.three, sceneData);
        runtime.geometries = model.geometries;
        runtime.materials = model.materials;
        runtime.modelGroup = model.modelGroup;
        runtime.scene.add(model.modelGroup);
      }

      state.modelDirty = false;
    },

    renderFrame() {
      const state = getState(this);
      const runtime = state.runtime;

      if (!runtime) {
        return;
      }

      runtime.camera.zoom = clampCanvasScale(this.properties.scale);
      runtime.camera.updateProjectionMatrix();

      if (runtime.modelGroup) {
        runtime.modelGroup.rotation.set(
          toRadians(state.rotationX),
          toRadians(state.rotationY),
          0,
        );
      }

      runtime.renderer.render(runtime.scene, runtime.camera);
    },

    disposeModelResources() {
      const runtime = getState(this).runtime;

      if (!runtime) {
        return;
      }

      for (const geometry of runtime.geometries) {
        geometry.dispose();
      }
      for (const material of runtime.materials) {
        material.dispose();
      }
      runtime.geometries = [];
      runtime.materials = [];
    },

    disposeRuntime() {
      const state = getState(this);
      const runtime = state.runtime;

      if (!runtime) {
        return;
      }

      if (runtime.modelGroup) {
        runtime.scene.remove(runtime.modelGroup);
        runtime.modelGroup = null;
      }
      this.disposeModelResources();
      runtime.renderer.dispose();
      state.runtime = null;
      state.modelDirty = true;
    },
  },
});
