import { createScopedThreejs } from "threejs-miniprogram";
import type {
  ThreeCamera,
  ThreeGeometry,
  ThreeMaterial,
  ThreeNamespace,
  ThreeObject,
  ThreeRenderer,
  ThreeTexture,
} from "threejs-miniprogram";
import {
  clampCanvasScale,
  normalizeCanvasRotation,
  THREE_TOUCH_PITCH_SENSITIVITY,
  TOUCH_ROTATION_SENSITIVITY,
  ViewportGestureController,
} from "../../lib/floorplan/gesture";
import type { UserCamera, OverviewCamera } from "../../lib/floorplan/camera-navigation";
import {
  cameraAtRelativeYaw,
  clampUserCameraFov,
  DEFAULT_USER_CAMERA_FOV_HORIZONTAL_DEG,
  horizontalFovForOpticalScale,
  opticalScaleForHorizontalFov,
} from "../../lib/floorplan/camera-navigation";
import type { ThreeFurnitureItem, ThreeSceneData } from "../../lib/floorplan/three-scene";
import {
  buildFurnitureModelGroup,
  buildStructureModelGroup,
  getThreeWorldScale,
  THREE_CAMERA_HEIGHT,
  THREE_CAMERA_WIDTH,
  toThreePoint,
} from "../../lib/floorplan/three-scene";
import {
  furnitureModelUrl,
  placeFurnitureModel,
  splitFurnitureByModel,
} from "../../lib/gltf/furniture-models";
import { FurnitureModelCache, makeWxLoadTexture } from "../../lib/gltf/wx-model-loader";

const CANVAS_MIN_MEASURED_PX = 50;
// 真实橡木地板贴图(内置无缝图,平铺;取代早期程序化木纹)
const FLOOR_TEXTURE_PATH = "assets/textures/wood-floor.jpg";

// 预览与供应商输出共享 3:4 竖向画幅；截图导出完整视口，禁止二次中心裁剪。
const THUMB_EXPORT_WIDTH = 720;
const THUMB_EXPORT_HEIGHT = 960;
const THUMB_BACKGROUND_COLOR = 0xf3efe7;
let thumbnailExportSequence = 0;
// 用户视角默认展示参数；提交渲染时页面会显式发送完整高度与 FOV。
const INTERIOR_EYE_HEIGHT_MM = 1500;
const INTERIOR_TARGET_HEIGHT_MM = 1200;
const INTERIOR_YAW_SENSITIVITY = 0.3; // 单指水平拖 → 视线偏转(度/px)

// 俯视正交机位预设(overview 模式):default=户型确认页(略斜看结构);
// dollhouse=布局页鸟瞰(更陡,减少近墙对小房间的遮挡,家具都看得到)。值经真机构图评审确定。
// targetY 仅为初始瞄准高度,renderFrame 每帧按场景实际墙顶重算(半墙高)保证垂直居中
const OVERVIEW_CAMERA_PRESETS = {
  default: { eye: [4.0, 9.15, 4.7] as const, targetY: 0.55 },
  dollhouse: { eye: [2.7, 12.5, 3.2] as const, targetY: 0.4 },
};

type ThreeRuntime = {
  camera: ThreeCamera;
  canvas: unknown;
  canvasHeight: number;
  canvasWidth: number;
  // 木纹地板贴图(程序化生成,一次建成复用);随 runtime 一起 dispose
  floorTexture: ThreeTexture | null;
  // 真实家具模型缓存(按 URL);模型异步加载,随 runtime 生命周期
  furnitureCache: FurnitureModelCache;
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
  // 首次建画布时布局未稳定的重试次数(量到 0 尺寸不建 1px 画布,延迟重试)
  canvasInitRetries: number;
  // 室内视角单指水平拖的视线偏转(度),切换机位(interiorCamera prop)时归零
  // 双指缩放期间的临时水平 FOV；松手后随 camerachange 一次性提交页面持久化。
  interiorGestureFovDeg: number | null;
  interiorYawBase: number;
  interiorYawDeg: number;
  // 家具模型异步加载的代际:每次重建 +1;旧代的加载回来时丢弃(房间已切),避免脏加。
  furnitureGen: number;
  // 当代家具模型加载/回退全部 settle 的 Promise;缩略图截图前等待,避免截到临时体块
  furnitureSettled: Promise<void> | null;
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
      canvasInitRetries: 0,
      gesture: null,
      furnitureGen: 0,
      furnitureSettled: null,
      interiorGestureFovDeg: null,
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
    // overview=正交俯视旋转模型(户型页);interior=室内平视机位(出图预览);
    // roomOverview=抬高透视俯瞰整房(逐空间浏览,配合 overviewCamera prop)
    cameraMode: {
      type: String,
      value: "overview",
    },
    // 俯视机位预设(仅 overview 模式生效):default=户型确认页;dollhouse=布局页鸟瞰(更陡)
    overviewPreset: {
      type: String,
      value: "default",
    },
    // 室内机位(世界毫米,UserCamera 形状);null 时 interior 模式退回俯视
    interiorCamera: {
      type: null,
      value: null as UserCamera | null,
    },
    interiorEyeHeightMm: {
      type: Number,
      value: INTERIOR_EYE_HEIGHT_MM,
    },
    interiorTargetHeightMm: {
      type: Number,
      value: INTERIOR_TARGET_HEIGHT_MM,
    },
    interiorNearMm: {
      type: Number,
      value: 50,
    },
    interiorFarMm: {
      type: Number,
      value: 50000,
    },
    // 俯视全景机位(浏览用,含抬高/注视高度/fov);cameraMode="roomOverview" 时生效
    overviewCamera: {
      type: null,
      value: null as OverviewCamera | null,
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
      state.interiorGestureFovDeg = null;
      state.interiorYawBase = 0;
      state.interiorYawDeg = 0;
      this.renderFrame();
    },

    "interiorEyeHeightMm, interiorTargetHeightMm, interiorNearMm, interiorFarMm"() {
      this.renderFrame();
    },

    overviewCamera() {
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
        getScale: () => {
          if (this.properties.cameraMode === "interior") {
            const camera = this.interiorWorldCamera();
            return camera
              ? opticalScaleForHorizontalFov(camera.fovHorizontalDeg)
              : 1;
          }
          return this.properties.scale;
        },
        onPinchScale: (scale) => {
          if (this.properties.cameraMode === "interior") {
            const worldCamera = this.interiorWorldCamera();
            if (!worldCamera) {
              return;
            }
            // 室内模式只改变水平 FOV：不缩放 Canvas、不推拉眼位与注视点。
            state.interiorGestureFovDeg = horizontalFovForOpticalScale(scale);
            this.renderFrame();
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
            // 单指水平拖 = 连续偏航；不做角度钳制，允许水平转满 360°。
            const candidate = state.interiorYawBase + deltaX * INTERIOR_YAW_SENSITIVITY;
            state.interiorYawDeg = normalizeCanvasRotation(candidate);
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
    interiorWorldCamera(): UserCamera | null {
      const preset = this.properties.interiorCamera as UserCamera | null;

      if (!preset) {
        return null;
      }

      const state = getState(this);
      const rotated = cameraAtRelativeYaw(preset, state.interiorYawDeg);
      return {
        ...rotated,
        fovHorizontalDeg:
          state.interiorGestureFovDeg ?? rotated.fovHorizontalDeg,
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
        const fovVertical = this.verticalFovDeg(
          DEFAULT_USER_CAMERA_FOV_HORIZONTAL_DEG,
          aspect,
        );
        runtime.interiorCamera = new runtime.three.PerspectiveCamera(fovVertical, aspect, 0.05, 50);
      }

      return runtime.interiorCamera;
    },

    // 水平 FOV(度)→ three 垂直 FOV(度),按画布宽高比换算(与后端水平 FOV 同口径)
    verticalFovDeg(horizontalDeg: number, aspect: number): number {
      return (
        (2 * Math.atan(Math.tan(toRadians(horizontalDeg / 2)) / aspect) * 180) / Math.PI
      );
    },

    // 真实橡木地板贴图(内置 JPEG):读字节 → 写临时文件 → 加载(与家具贴图同一条已验证路径;
    // 包内路径直接给 TextureLoader 在真机上不生效)。异步,到位后置脏重建 + 补一帧。
    loadFloorTexture(): void {
      const runtime = getState(this).runtime;
      if (!runtime) {
        return;
      }
      const three = runtime.three;
      wx.getFileSystemManager().readFile({
        filePath: FLOOR_TEXTURE_PATH,
        success: (res) => {
          makeWxLoadTexture(three)(new Uint8Array(res.data as ArrayBuffer), "image/jpeg")
            .then((texture) => {
              const state = getState(this);
              if (!state.runtime) {
                return;
              }
              texture.wrapS = three.RepeatWrapping;
              texture.wrapT = three.RepeatWrapping;
              texture.encoding = three.sRGBEncoding;
              state.runtime.floorTexture = texture;
              state.modelDirty = true;
              this.rebuildStructureModel();
              this.renderFrame();
            })
            .catch(() => {}); // 失败:地板退回纯色
        },
        fail: () => {},
      });
    },

    // 画布尺寸适配:按元素当前布局尺寸重建画布缓冲与正交相机。
    // 原生画布只能运行时量取,首次激活时布局可能未稳定(量到小尺寸并被
    // renderer.setSize 内联样式锁死),所以每次激活都重新适配一次
    fitCanvasSize(runtime: ThreeRuntime): void {
      this.createSelectorQuery()
        .select("#structure-webgl")
        .fields({ node: true, size: true })
        .exec((results) => {
          const result = results[0] as { height?: number; width?: number } | undefined;
          const state = getState(this);
          const rt = state.runtime;

          if (!rt || rt !== runtime || !result?.width || !result?.height) {
            return;
          }

          const width = Math.max(1, Math.round(result.width));
          const height = Math.max(1, Math.round(result.height));

          if (width === rt.canvasWidth && height === rt.canvasHeight) {
            return;
          }

          const pixelRatio = wx.getWindowInfo().pixelRatio;
          const canvas = rt.canvas as { width: number; height: number };
          canvas.width = Math.round(width * pixelRatio);
          canvas.height = Math.round(height * pixelRatio);
          rt.canvasWidth = width;
          rt.canvasHeight = height;
          rt.renderer.setSize(width, height, false);

          // 正交相机按新宽高比重建(机位沿用当前预设;lookAt/缩放由 renderFrame 每帧校准)
          const aspect = width / height;
          const baseAspect = THREE_CAMERA_WIDTH / THREE_CAMERA_HEIGHT;
          const halfWidth =
            (aspect < baseAspect ? THREE_CAMERA_WIDTH : THREE_CAMERA_HEIGHT * aspect) / 2;
          const halfHeight = halfWidth / aspect;
          const camera = new rt.three.OrthographicCamera(
            -halfWidth,
            halfWidth,
            halfHeight,
            -halfHeight,
            0.1,
            100,
          );
          const overview =
            OVERVIEW_CAMERA_PRESETS[
              this.properties.overviewPreset === "dollhouse" ? "dollhouse" : "default"
            ];
          camera.position.set(overview.eye[0], overview.eye[1], overview.eye[2]);
          rt.camera = camera;
          rt.interiorCamera = null; // 室内相机按新宽高比懒重建
          this.renderFrame();
        });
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
          // 已激活过:先按当前布局重新适配画布尺寸,再重绘
          this.fitCanvasSize(state.runtime);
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

            // 布局未稳定时可能量到 0/极小尺寸(flex 高度链未解算完):
            // 不建 1px 画布,延迟重试;setSize 的 updateStyle 会把内联样式锁成小尺寸,
            // 一旦写上元素就永远量不回来,所以这里必须先拿到可信尺寸
            const measuredWidth = Math.round(result?.width ?? 0);
            const measuredHeight = Math.round(result?.height ?? 0);

            if (measuredWidth < CANVAS_MIN_MEASURED_PX || measuredHeight < CANVAS_MIN_MEASURED_PX) {
              if (state.canvasInitRetries < 10) {
                state.canvasInitRetries += 1;
                setTimeout(() => this.renderThreeStructure(), 80);
              }
              return;
            }
            state.canvasInitRetries = 0;

            const pixelRatio = wx.getWindowInfo().pixelRatio;
            const canvasWidth = measuredWidth;
            const canvasHeight = measuredHeight;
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
            // 较陡俯角:能看进室内地板,与主流 3D 户型视角一致;视点抬至模型体量中心
            // (约半墙高)使模型垂直居中。布局页鸟瞰(dollhouse)用更陡机位减少近墙遮挡。
            const overview =
              OVERVIEW_CAMERA_PRESETS[
                this.properties.overviewPreset === "dollhouse" ? "dollhouse" : "default"
              ];
            camera.position.set(overview.eye[0], overview.eye[1], overview.eye[2]);
            camera.lookAt(0, overview.targetY, 0);

            // preserveDrawingBuffer:snapshotView 截图依赖渲染缓冲在 render 后保留
            const renderer = new three.WebGLRenderer({
              alpha: true,
              antialias: true,
              canvas,
              preserveDrawingBuffer: true,
            });
            renderer.setPixelRatio(pixelRatio);
            // updateStyle=false:只设缓冲尺寸,不写内联样式(元素尺寸始终由 CSS 100% 决定,
            // 否则首次量到的小尺寸会被内联样式永久锁死)
            renderer.setSize(canvasWidth, canvasHeight, false);
            renderer.setClearColor(0xf7f8fa, 0);
            renderer.outputEncoding = three.sRGBEncoding; // 木纹贴图色彩正确、白墙不发灰
            renderer.shadowMap.enabled = true;
            renderer.shadowMap.type = three.PCFSoftShadowMap; // 软阴影

            // 半球光(天光偏冷、地反偏暖)给白墙自然明暗过渡 + 低环境光托底
            scene.add(new three.HemisphereLight(0xeef2ff, 0xe6d8c2, 0.7));
            scene.add(new three.AmbientLight(0xffffff, 0.26));
            // 主光投软阴影:家具落影到地板,是真实感的主要来源
            const keyLight = new three.DirectionalLight(0xffffff, 0.62);
            keyLight.position.set(3.4, 9.2, 4.6);
            keyLight.castShadow = true;
            keyLight.shadow.mapSize.width = 1024;
            keyLight.shadow.mapSize.height = 1024;
            keyLight.shadow.bias = -0.0006; // 抑制自阴影摩尔纹(shadow acne)
            keyLight.shadow.radius = 3;
            const shadowCam = keyLight.shadow.camera;
            shadowCam.left = -4;
            shadowCam.right = 4;
            shadowCam.top = 4;
            shadowCam.bottom = -4;
            shadowCam.near = 0.5;
            shadowCam.far = 22;
            shadowCam.updateProjectionMatrix();
            scene.add(keyLight);
            // 补光:无阴影,压暗面死灰
            const fillLight = new three.DirectionalLight(0xffffff, 0.16);
            fillLight.position.set(-4, 6, -4.5);
            scene.add(fillLight);

            state.runtime = {
              camera,
              canvas,
              canvasHeight,
              canvasWidth,
              floorTexture: null,
              furnitureCache: new FurnitureModelCache(three),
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
            this.loadFloorTexture(); // 地板真图异步加载,到位后自动重建
            // 首量化取时布局可能未稳定,延迟复核一次画布尺寸
            setTimeout(() => {
              const current = getState(this).runtime;
              if (current) {
                this.fitCanvasSize(current);
              }
            }, 80);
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
      state.furnitureGen += 1; // 作废上一次未回来的家具模型异步加载
      state.furnitureSettled = null; // 重建期间截图不等待上一代家具

      const sceneData = this.properties.sceneData as ThreeSceneData | null;

      if (sceneData) {
        const root = new runtime.three.Group();
        const structure = buildStructureModelGroup(runtime.three, sceneData, {
          floorTexture: runtime.floorTexture,
        });
        root.add(structure.modelGroup);
        runtime.geometries = [...structure.geometries];
        runtime.materials = [...structure.materials];

        const furniture = this.properties.furniture as ThreeFurnitureItem[] | null;

        if (furniture && furniture.length > 0) {
          // 已映射家具 → 真实 glTF 模型(异步);其余 → 体块(同步,即时可见)
          const { mapped, unmapped } = splitFurnitureByModel(furniture);
          const boxes = buildFurnitureModelGroup(runtime.three, sceneData, unmapped);
          root.add(boxes.modelGroup);
          runtime.geometries.push(...boxes.geometries);
          runtime.materials.push(...boxes.materials);
          state.furnitureSettled = this.loadFurnitureModels(mapped, sceneData, root, state.furnitureGen);
        } else {
          state.furnitureSettled = null;
        }

        runtime.modelGroup = root;
        runtime.scene.add(root);
      }

      state.modelDirty = false;
    },

    // 逐件异步加载真实家具模型:到位后 fit-to-footprint 摆位、加进当前模型组、补一帧。
    // 单件失败回退到体块(与未映射家具一致),保证 3D 与 2D 家具清单始终一致;
    // 房间已切(gen 变化)则丢弃。返回全部加载/回退 settle 的 Promise(缩略图截图前等待用)。
    loadFurnitureModels(
      mapped: ReturnType<typeof splitFurnitureByModel>["mapped"],
      sceneData: ThreeSceneData,
      root: ThreeObject,
      gen: number,
    ): Promise<void> {
      const runtime = getState(this).runtime;
      if (!runtime) {
        return Promise.resolve();
      }
      const pending = mapped.map(({ def, item }) =>
        runtime.furnitureCache
          .loadClone(furnitureModelUrl(def.file))
          .then((model) => {
            const state = getState(this);
            if (!state.runtime || state.furnitureGen !== gen) {
              return; // 房间已切,丢弃这次加载
            }
            root.add(placeFurnitureModel(state.runtime.three, model, item, sceneData, def.offsetDeg));
            this.renderFrame();
          })
          .catch((error: unknown) => {
            // 真实模型不可用(网络/解析):记日志并回退体块,不让该件凭空消失
            console.warn(`[structure-viewer-3d] 家具模型加载失败,回退体块: ${def.file}`, error);
            const state = getState(this);
            if (!state.runtime || state.furnitureGen !== gen) {
              return;
            }
            const boxes = buildFurnitureModelGroup(state.runtime.three, sceneData, [item]);
            state.runtime.geometries.push(...boxes.geometries);
            state.runtime.materials.push(...boxes.materials);
            root.add(boxes.modelGroup);
            this.renderFrame();
          }),
      );
      // 单件成功/回退都视为 settle(已 catch);全部完成后画面上的家具即定型
      return Promise.all(pending).then(() => undefined);
    },

    // 等待当代真实家具模型加载/回退完成(带超时兜底):机位缩略图截图前调用,
    // 避免弱网下截到临时体块。超时仍正常返回,不阻塞截图流程。
    waitFurnitureSettled(timeoutMs = 8000): Promise<void> {
      const pending = getState(this).furnitureSettled;
      if (!pending) {
        return Promise.resolve();
      }
      return Promise.race([
        pending,
        new Promise<void>((resolve) => {
          setTimeout(resolve, timeoutMs);
        }),
      ]);
    },

    renderFrame(overrideCamera?: UserCamera) {
      const state = getState(this);
      const runtime = state.runtime;

      if (!runtime) {
        return;
      }

      const sceneData = this.properties.sceneData as ThreeSceneData | null;

      // 俯视全景(浏览):抬高透视相机框整房。overrideCamera(缩略图)始终走平视,不入此路。
      if (!overrideCamera && this.properties.cameraMode === "roomOverview" && sceneData) {
        const over = this.properties.overviewCamera as OverviewCamera | null;
        const camera = over ? this.ensureInteriorCamera() : null;

        if (over && camera) {
          if (runtime.modelGroup) {
            runtime.modelGroup.rotation.set(0, 0, 0); // 固定取景,不随手势旋转
          }
          const scale = getThreeWorldScale(sceneData.bounds);
          const eye = toThreePoint({ x: over.eyeXMm, y: over.eyeYMm }, sceneData.bounds, scale);
          const target = toThreePoint(
            { x: over.targetXMm, y: over.targetYMm },
            sceneData.bounds,
            scale,
          );
          const aspect = runtime.canvasWidth / Math.max(runtime.canvasHeight, 1);
          camera.fov = this.verticalFovDeg(over.fovDeg, aspect);
          camera.updateProjectionMatrix();
          // 捏合缩放:沿视线方向推拉机位(dolly),注视点不动、构图中心不变
          const zoom = clampCanvasScale(this.properties.scale);
          camera.position.set(
            target.x + (eye.x - target.x) / zoom,
            (over.targetHeightMm + (over.eyeHeightMm - over.targetHeightMm) / zoom) * scale,
            target.z + (eye.z - target.z) / zoom,
          );
          camera.lookAt(target.x, over.targetHeightMm * scale, target.z);
          runtime.renderer.render(runtime.scene, camera);
          return;
        }
      }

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
          const aspect = runtime.canvasWidth / Math.max(runtime.canvasHeight, 1);
          // UserCamera 是室内模式唯一 FOV 来源。
          const horizontalFov = clampUserCameraFov(worldCamera.fovHorizontalDeg);
          camera.fov = this.verticalFovDeg(horizontalFov, aspect);
          const perspectiveCamera = camera as ThreeCamera & {
            far: number;
            near: number;
          };
          perspectiveCamera.near = Math.max(
            Number(this.properties.interiorNearMm) * scale,
            0.0001,
          );
          perspectiveCamera.far = Math.max(
            Number(this.properties.interiorFarMm) * scale,
            perspectiveCamera.near + 0.0001,
          );
          camera.updateProjectionMatrix();
          const eyeHeightMm =
            Number(this.properties.interiorEyeHeightMm) || INTERIOR_EYE_HEIGHT_MM;
          const targetHeightMm =
            Number(this.properties.interiorTargetHeightMm) || INTERIOR_TARGET_HEIGHT_MM;
          camera.position.set(eye.x, eyeHeightMm * scale, eye.z);
          camera.lookAt(target.x, targetHeightMm * scale, target.z);
          runtime.renderer.render(runtime.scene, camera);
          return;
        }
      }

      runtime.camera.zoom = clampCanvasScale(this.properties.scale);
      runtime.camera.updateProjectionMatrix();

      const rotX = toRadians(state.rotationX);
      const rotY = toRadians(state.rotationY);

      if (runtime.modelGroup) {
        runtime.modelGroup.rotation.set(rotX, rotY, 0);
      }

      // 画面居中自校准:把模型三维包围盒角点投影到当前相机平面,量出实际偏移,
      // 瞄准点平移同样的量——不依赖任何预设经验值,任意户型/画布比例/旋转角都居中
      if (sceneData && sceneData.walls.length > 0) {
        const bounds = sceneData.bounds;
        const worldScale = getThreeWorldScale(bounds);
        const halfX = ((bounds.maxX - bounds.minX) / 2) * worldScale;
        const halfZ = ((bounds.maxY - bounds.minY) / 2) * worldScale;
        const top = Math.max(...sceneData.walls.map((wall) => wall.top)) * worldScale;

        // 相机基向量(眼位置取自相机,初始瞄准点 = 模型中心)
        const eye = runtime.camera.position;
        const target0 = { x: 0, y: top / 2, z: 0 };
        let fx = target0.x - eye.x;
        let fy = target0.y - eye.y;
        let fz = target0.z - eye.z;
        const fLen = Math.hypot(fx, fy, fz) || 1;
        fx /= fLen;
        fy /= fLen;
        fz /= fLen;
        // right = normalize(cross(forward, +Y));up = cross(right, forward)
        let rx = -fz;
        let rz = fx;
        const rLen = Math.hypot(rx, rz) || 1;
        rx /= rLen;
        rz /= rLen;
        const ux = -rz * fy;
        const uy = rz * fx - rx * fz;
        const uz = rx * fy;

        const cosX = Math.cos(rotX);
        const sinX = Math.sin(rotX);
        const cosY = Math.cos(rotY);
        const sinY = Math.sin(rotY);
        let minSx = Infinity;
        let maxSx = -Infinity;
        let minSy = Infinity;
        let maxSy = -Infinity;
        for (const px of [-halfX, halfX]) {
          for (const py of [0, top]) {
            for (const pz of [-halfZ, halfZ]) {
              // 与 modelGroup.rotation 同口径的 Euler XYZ(z=0) 旋转
              const qx = cosY * px + sinY * pz;
              const qy = sinX * sinY * px + cosX * py - sinX * cosY * pz;
              const qz = -cosX * sinY * px + sinX * py + cosX * cosY * pz;
              const dx = qx - target0.x;
              const dy = qy - target0.y;
              const dz = qz - target0.z;
              const sx = dx * rx + dz * rz;
              const sy = dx * ux + dy * uy + dz * uz;
              minSx = Math.min(minSx, sx);
              maxSx = Math.max(maxSx, sx);
              minSy = Math.min(minSy, sy);
              maxSy = Math.max(maxSy, sy);
            }
          }
        }
        const offsetX = (minSx + maxSx) / 2;
        const offsetY = (minSy + maxSy) / 2;
        runtime.camera.lookAt(
          target0.x + rx * offsetX + ux * offsetY,
          target0.y + uy * offsetY,
          target0.z + rz * offsetX + uz * offsetY,
        );
      }

      runtime.renderer.render(runtime.scene, runtime.camera);
    },

    // 画面截图(机位缩略图用):传 camera 时按该机位渲染一帧后导出临时图片，
    // 不改组件属性；可见画布调用方如需恢复当前画面，可在截图后自行 renderFrame。
    snapshotView(camera?: UserCamera): Promise<string> {
      const runtime = getState(this).runtime;

      if (!runtime) {
        return Promise.reject(new Error("3D 场景未就绪"));
      }

      // 截图期间换不透明暖色底:jpg 无透明通道,透明底会导出成黑色。
      // 直接导出完整 canvas，确保用户预览与冻结 CameraViewportContract 一致。
      runtime.renderer.setClearColor(THUMB_BACKGROUND_COLOR, 1);
      this.renderFrame(camera);

      const canvasW = runtime.canvasWidth;
      const canvasH = runtime.canvasHeight;
      return new Promise((resolve, reject) => {
        const restore = () => {
          // 只恢复透明清屏色;画面由调用方在批量截图后统一 renderFrame 恢复,
          // 这里重绘会让大图区在逐机位截图间来回闪帧
          runtime.renderer.setClearColor(0xf7f8fa, 0);
        };
        const exportSnapshot = () => {
          if (getState(this).runtime !== runtime) {
            restore();
            reject(new Error("3D 场景已切换，取消旧缩略图截图"));
            return;
          }
          const canvas = runtime.canvas as WechatMiniprogram.Canvas;
          const resolveFromCanvasDataUrl = (primaryError: unknown) => {
            try {
              // 部分真机基础库对 WebGL canvasToTempFilePath 仍可能失败；直接读取
              // Canvas 数据并落到小程序本地文件，保证缩略图仍可交给 <image> 展示。
              const dataUrl = canvas.toDataURL("image/jpeg", 0.9);
              const marker = ";base64,";
              const markerIndex = dataUrl.indexOf(marker);
              if (markerIndex < 0) {
                throw new Error("Canvas 未返回 base64 图片数据");
              }
              thumbnailExportSequence += 1;
              // 循环覆盖有限数量的兜底文件，避免用户反复进入页面后占满本地存储。
              const fileSlot = thumbnailExportSequence % 64;
              const filePath = `${wx.env.USER_DATA_PATH}/render-space-thumb-${fileSlot}.jpg`;
              wx.getFileSystemManager().writeFileSync(
                filePath,
                dataUrl.slice(markerIndex + marker.length),
                "base64",
              );
              restore();
              resolve(filePath);
            } catch (fallbackError) {
              restore();
              const primaryMessage = primaryError instanceof Error
                ? primaryError.message
                : String(primaryError);
              const fallbackMessage = fallbackError instanceof Error
                ? fallbackError.message
                : String(fallbackError);
              reject(new Error(
                `Canvas 导出失败: ${primaryMessage}; dataURL 降级失败: ${fallbackMessage}`,
              ));
            }
          };
          wx.canvasToTempFilePath({
            canvas,
            x: 0,
            y: 0,
            width: canvasW,
            height: canvasH,
            destWidth: THUMB_EXPORT_WIDTH,
            destHeight: THUMB_EXPORT_HEIGHT,
            fileType: "jpg",
            quality: 0.9,
            success: (result) => {
              restore();
              resolve(result.tempFilePath);
            },
            fail: (error) => {
              resolveFromCanvasDataUrl(new Error(error.errMsg));
            },
          }, this);
        };
        const canvas = runtime.canvas as WechatMiniprogram.Canvas & {
          requestAnimationFrame?: (callback: () => void) => number;
        };
        const renderSettledFrame = () => {
          if (getState(this).runtime !== runtime) {
            exportSnapshot();
            return;
          }
          this.renderFrame(camera);
          exportSnapshot();
        };
        // 真机 WebGL 提交给 GPU 是异步的。至少跨两个 Canvas 帧后再导出，避免
        // 开发者工具可见、体验版却截到空缓冲或 canvasToTempFilePath 失败。
        if (typeof canvas.requestAnimationFrame === "function") {
          canvas.requestAnimationFrame(() => {
            canvas.requestAnimationFrame(renderSettledFrame);
          });
        } else {
          setTimeout(renderSettledFrame, 34);
        }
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
      runtime.furnitureCache.clear();
      if (runtime.floorTexture) {
        runtime.floorTexture.dispose();
      }
      runtime.renderer.dispose();
      state.runtime = null;
      state.modelDirty = true;
    },
  },
});
