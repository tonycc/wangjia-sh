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
import type { CameraPreset } from "../../lib/floorplan/camera-presets";
import { adaptiveFovDeg } from "../../lib/floorplan/camera-presets";
import type { ThreeFurnitureItem, ThreeSceneData } from "../../lib/floorplan/three-scene";
import {
  buildFurnitureModelGroup,
  buildStructureModelGroup,
  getThreeWorldScale,
  THREE_CAMERA_HEIGHT,
  THREE_CAMERA_WIDTH,
  toThreePoint,
} from "../../lib/floorplan/three-scene";

const CANVAS_FALLBACK_WIDTH = 610;
const CANVAS_FALLBACK_HEIGHT = 430;
// 室内视角:与后端 camera_for_room 同一冻结参数(眼高 1.5m、视线落点 1.2m、水平 FOV 72°)
const INTERIOR_EYE_HEIGHT_MM = 1500;
const INTERIOR_TARGET_HEIGHT_MM = 1200;
const INTERIOR_FOV_HORIZONTAL_DEG = 60; // ≈30mm 等效,人眼平视自然、边缘不变形(原 72°≈24mm 偏广)
const INTERIOR_YAW_SENSITIVITY = 0.3; // 单指水平拖 → 视线偏转(度/px)

type ThreeRuntime = {
  camera: ThreeCamera;
  canvas: unknown;
  canvasHeight: number;
  canvasWidth: number;
  geometries: ThreeGeometry[];
  // 室内透视相机懒建(fov 依画布宽高比换算),与俯视正交相机并存按模式选用
  interiorCamera: ThreeCamera | null;
  materials: ThreeMaterial[];
  modelGroup: ThreeObject | null;
  renderer: ThreeRenderer;
  scene: ThreeObject;
  three: ThreeNamespace;
};

type StructureViewerState = {
  gesture: ViewportGestureController | null;
  // 室内视角单指水平拖的视线偏转(度),切换机位(interiorCamera prop)时归零
  interiorYawBase: number;
  interiorYawDeg: number;
  // sceneData/furniture 变化后置脏；下次激活或立即（激活中）重建模型组，renderer 与场景复用。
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
      interiorYawBase: 0,
      interiorYawDeg: 0,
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
    // overview=俯视旋转模型(户型页现状);interior=室内透视机位(渲染预览)
    cameraMode: {
      type: String,
      value: "overview",
    },
    // 室内机位(世界毫米,CameraPreset 形状);null 时 interior 模式退回俯视
    interiorCamera: {
      type: null,
      value: null as CameraPreset | null,
    },
    // 家具体块(toThreeFurnitureItems 输出);null/[] 不渲染家具层
    furniture: {
      type: null,
      value: null as ThreeFurnitureItem[] | null,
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

    cameraMode() {
      this.renderFrame();
    },

    furniture() {
      getState(this).modelDirty = true;

      if (this.properties.active) {
        this.renderThreeStructure();
      }
    },

    interiorCamera() {
      const state = getState(this);
      state.interiorYawBase = 0;
      state.interiorYawDeg = 0;
      this.renderFrame();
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
          // 室内视角焦距冻结(与控制图同构图),忽略捏合
          if (this.properties.cameraMode === "interior") {
            return;
          }
          this.triggerEvent("scalechange", { scale: clampCanvasScale(scale) });
        },
        onRotateBegin: () => {
          state.rotationBaseX = state.rotationX;
          state.rotationBaseY = state.rotationY;
          state.interiorYawBase = state.interiorYawDeg;
        },
        onRotateMove: (deltaX, deltaY) => {
          if (this.properties.cameraMode === "interior") {
            state.interiorYawDeg = state.interiorYawBase + deltaX * INTERIOR_YAW_SENSITIVITY;
            this.renderFrame();
            return;
          }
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

      // 室内视角:松手后回传当前机位(含视线偏转),页面以此提交渲染
      if (this.properties.cameraMode === "interior") {
        const worldCamera = this.interiorWorldCamera();

        if (worldCamera) {
          this.triggerEvent("camerachange", worldCamera);
        }
      }
    },

    updateThreeRotation(rotationX: number, rotationY: number) {
      const state = getState(this);
      state.rotationX = normalizeCanvasRotation(rotationX);
      state.rotationY = normalizeCanvasRotation(rotationY);
      this.renderFrame();
    },

    // 当前生效的室内机位(prop 机位 + 手势视线偏转),世界毫米
    interiorWorldCamera(): CameraPreset | null {
      const preset = this.properties.interiorCamera as CameraPreset | null;

      if (!preset) {
        return null;
      }

      const yawRad = toRadians(getState(this).interiorYawDeg);
      const deltaX = preset.targetXMm - preset.eyeXMm;
      const deltaY = preset.targetYMm - preset.eyeYMm;
      const cos = Math.cos(yawRad);
      const sin = Math.sin(yawRad);
      return {
        eyeXMm: preset.eyeXMm,
        eyeYMm: preset.eyeYMm,
        targetXMm: preset.eyeXMm + deltaX * cos - deltaY * sin,
        targetYMm: preset.eyeYMm + deltaX * sin + deltaY * cos,
      };
    },

    ensureInteriorCamera(): ThreeCamera | null {
      const runtime = getState(this).runtime;

      if (!runtime) {
        return null;
      }

      if (!runtime.interiorCamera) {
        const aspect = runtime.canvasWidth / Math.max(runtime.canvasHeight, 1);
        // 垂直 FOV 每帧按机位自适应更新(见 renderFrame);此处给初始占位值
        const fovVertical = this.verticalFovDeg(INTERIOR_FOV_HORIZONTAL_DEG, aspect);
        runtime.interiorCamera = new runtime.three.PerspectiveCamera(fovVertical, aspect, 0.05, 60);
      }

      return runtime.interiorCamera;
    },

    // 水平 FOV(度)→ three 垂直 FOV(度),按画布宽高比换算(与后端水平 FOV 同口径)
    verticalFovDeg(horizontalDeg: number, aspect: number): number {
      return (
        (2 * Math.atan(Math.tan(toRadians(horizontalDeg / 2)) / aspect) * 180) / Math.PI
      );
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

            // preserveDrawingBuffer:snapshotView 截图依赖渲染缓冲在 render 后保留
            const renderer = new three.WebGLRenderer({
              alpha: true,
              antialias: true,
              canvas,
              preserveDrawingBuffer: true,
            });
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
              canvas,
              canvasHeight,
              canvasWidth,
              geometries: [],
              interiorCamera: null,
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
        const root = new runtime.three.Group();
        const structure = buildStructureModelGroup(runtime.three, sceneData);
        root.add(structure.modelGroup);
        runtime.geometries = [...structure.geometries];
        runtime.materials = [...structure.materials];

        const furniture = this.properties.furniture as ThreeFurnitureItem[] | null;

        if (furniture && furniture.length > 0) {
          const furnitureModel = buildFurnitureModelGroup(runtime.three, sceneData, furniture);
          root.add(furnitureModel.modelGroup);
          runtime.geometries.push(...furnitureModel.geometries);
          runtime.materials.push(...furnitureModel.materials);
        }

        runtime.modelGroup = root;
        runtime.scene.add(root);
      }

      state.modelDirty = false;
    },

    renderFrame(overrideCamera?: CameraPreset) {
      const state = getState(this);
      const runtime = state.runtime;

      if (!runtime) {
        return;
      }

      const sceneData = this.properties.sceneData as ThreeSceneData | null;
      const worldCamera =
        overrideCamera
        ?? (this.properties.cameraMode === "interior" ? this.interiorWorldCamera() : null);

      if (worldCamera && sceneData) {
        const camera = this.ensureInteriorCamera();

        if (camera) {
          // 室内视角:模型组不旋转(相机与世界坐标对齐),缩放冻结
          if (runtime.modelGroup) {
            runtime.modelGroup.rotation.set(0, 0, 0);
          }
          const scale = getThreeWorldScale(sceneData.bounds);
          const eye = toThreePoint(
            { x: worldCamera.eyeXMm, y: worldCamera.eyeYMm },
            sceneData.bounds,
            scale,
          );
          const target = toThreePoint(
            { x: worldCamera.targetXMm, y: worldCamera.targetYMm },
            sceneData.bounds,
            scale,
          );
          // 自适应 FOV:小房间(eye 离 target 近)放宽广角,与后端同公式;每帧更新
          const aspect = runtime.canvasWidth / Math.max(runtime.canvasHeight, 1);
          camera.fov = this.verticalFovDeg(adaptiveFovDeg(worldCamera), aspect);
          camera.updateProjectionMatrix();
          camera.position.set(eye.x, INTERIOR_EYE_HEIGHT_MM * scale, eye.z);
          camera.lookAt(target.x, INTERIOR_TARGET_HEIGHT_MM * scale, target.z);
          runtime.renderer.render(runtime.scene, camera);
          return;
        }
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

    // 画面截图(机位缩略图用):渲染一帧后导出临时图片路径。
    // 传 camera 则按该机位出图(批量缩略图),不改组件状态;调用方随后自行 renderFrame 恢复
    snapshotView(camera?: CameraPreset): Promise<string> {
      const runtime = getState(this).runtime;

      if (!runtime) {
        return Promise.reject(new Error("3D 场景未就绪"));
      }

      this.renderFrame(camera);
      return new Promise((resolve, reject) => {
        wx.canvasToTempFilePath({
          canvas: runtime.canvas as WechatMiniprogram.Canvas,
          fileType: "jpg",
          quality: 0.8,
          success: (result) => resolve(result.tempFilePath),
          fail: (error) => reject(new Error(error.errMsg)),
        });
      });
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
