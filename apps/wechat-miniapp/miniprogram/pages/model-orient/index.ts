// 家具模型朝向标定器:逐个加载模型,点「转90°」把正面对齐参考箭头,读出每个模型的 offsetDeg,
// 最后把汇总的 MODEL_OFFSETS 整块粘回 lib/gltf/furniture-models.ts。开发者工具/真机均可跑。
import { createScopedThreejs } from "threejs-miniprogram";
import type {
  ThreeCamera,
  ThreeNamespace,
  ThreeObject,
  ThreeRenderer,
} from "threejs-miniprogram";
import { FURNITURE_MODEL_FILES, furnitureModelUrl } from "../../lib/gltf/furniture-models";
import { FurnitureModelCache } from "../../lib/gltf/wx-model-loader";

const FILES = FURNITURE_MODEL_FILES;

Page({
  data: {
    file: "",
    index: 0,
    offsetDeg: 0,
    result: "",
    status: "初始化…",
    total: FILES.length,
  },

  three: null as ThreeNamespace | null,
  glRenderer: null as ThreeRenderer | null,
  camera: null as ThreeCamera | null,
  scene: null as ThreeObject | null,
  cache: null as FurnitureModelCache | null,
  canvasNode: null as WechatMiniprogram.Canvas | null,
  model: null as ThreeObject | null, // 当前模型 clone
  placed: null as ThreeObject | null, // 加进场景的外层组
  offsets: {} as Record<string, number>,

  onReady(): void {
    wx.createSelectorQuery()
      .in(this)
      .select("#orient-canvas")
      .fields({ node: true, size: true })
      .exec((res) => {
        const result = res[0] as
          | { height: number; node: WechatMiniprogram.Canvas; width: number }
          | undefined;
        if (!result?.node) {
          this.setData({ status: "拿不到 canvas 节点" });
          return;
        }
        this.setupThree(result.node, result.width, result.height);
        void this.loadCurrent();
      },
      );
  },

  setupThree(canvasNode: WechatMiniprogram.Canvas, cssW: number, cssH: number): void {
    const pixelRatio = wx.getWindowInfo().pixelRatio;
    const width = Math.max(1, Math.round(cssW));
    const height = Math.max(1, Math.round(cssH));
    const canvas = canvasNode as unknown as { height: number; width: number };
    canvas.width = Math.round(width * pixelRatio);
    canvas.height = Math.round(height * pixelRatio);

    const three = createScopedThreejs(canvasNode);
    const scene = new three.Scene();
    const camera = new three.PerspectiveCamera(42, width / height, 0.01, 100);
    // 3/4 前上方视角:+x 朝屏幕右、+z 朝相机,箭头指 +x
    camera.position.set(1.6, 1.7, 2.6);
    camera.lookAt(0, 0.4, 0);

    const renderer = new three.WebGLRenderer({ alpha: false, antialias: true, canvas: canvasNode });
    renderer.setPixelRatio(pixelRatio);
    renderer.setSize(width, height);
    renderer.setClearColor(0xeef0f2, 1);
    renderer.outputEncoding = three.sRGBEncoding;

    scene.add(new three.HemisphereLight(0xeef2ff, 0xe6d8c2, 0.85));
    scene.add(new three.AmbientLight(0xffffff, 0.4));
    const key = new three.DirectionalLight(0xffffff, 0.6);
    key.position.set(2, 4, 3);
    scene.add(key);

    // 参考箭头:沿 +x 的橙色长条 + 箭头块(家具正面应转到与它同向)
    const arrowMat = new three.MeshBasicMaterial({ color: 0xf08a24 });
    const shaft = new three.Mesh(new three.BoxGeometry(1.1, 0.03, 0.05), arrowMat);
    shaft.position.set(0.75, 0.015, 0);
    scene.add(shaft);
    const headA = new three.Mesh(new three.BoxGeometry(0.24, 0.03, 0.05), arrowMat);
    headA.position.set(1.28, 0.015, 0.09);
    headA.rotation.set(0, Math.PI / 4, 0);
    scene.add(headA);
    const headB = new three.Mesh(new three.BoxGeometry(0.24, 0.03, 0.05), arrowMat);
    headB.position.set(1.28, 0.015, -0.09);
    headB.rotation.set(0, -Math.PI / 4, 0);
    scene.add(headB);

    this.three = three;
    this.scene = scene;
    this.camera = camera;
    this.glRenderer = renderer;
    this.canvasNode = canvasNode;
    this.cache = new FurnitureModelCache(three);
    this.startLoop();
  },

  startLoop(): void {
    const tick = (): void => {
      const { glRenderer, scene, camera, canvasNode } = this;
      if (!glRenderer || !scene || !camera || !canvasNode) {
        return;
      }
      glRenderer.render(scene, camera);
      canvasNode.requestAnimationFrame(tick);
    };
    tick();
  },

  // 把 clone 按当前 offset 摆好(offset 旋转 + 统一缩放到 ~1.5m + 居中落地),返回外层组
  place(model: ThreeObject, offsetDeg: number): ThreeObject {
    const three = this.three as ThreeNamespace;
    const inner = new three.Group();
    inner.add(model);
    inner.rotation.set(0, (offsetDeg * Math.PI) / 180, 0);
    inner.updateMatrixWorld(true);
    const size = new three.Box3().setFromObject(inner).getSize(new three.Vector3());
    const ratio = 1.5 / Math.max(size.x, size.z, 1e-4);
    inner.scale.set(ratio, ratio, ratio);
    inner.updateMatrixWorld(true);
    const box = new three.Box3().setFromObject(inner);
    const center = box.getCenter(new three.Vector3());
    inner.position.set(-center.x, -box.min.y, -center.z);
    const outer = new three.Group();
    outer.add(inner);
    return outer;
  },

  render(): void {
    const model = this.model;
    const scene = this.scene;
    if (!model || !scene) {
      return;
    }
    if (this.placed) {
      scene.remove(this.placed);
    }
    this.placed = this.place(model, this.data.offsetDeg);
    scene.add(this.placed);
  },

  async loadCurrent(): Promise<void> {
    const cache = this.cache;
    if (!cache) {
      return;
    }
    const index = this.data.index;
    const file = FILES[index];
    const offsetDeg = this.offsets[file] ?? 0;
    this.setData({ file, index, offsetDeg, status: "下载模型…" });
    try {
      const model = await cache.loadClone(furnitureModelUrl(file));
      this.model = model;
      this.render();
      this.setData({ status: "就绪 · 点「转90°」把正面对齐橙色箭头" });
    } catch (error) {
      this.setData({ status: `失败 ${error instanceof Error ? error.message : String(error)}` });
    }
  },

  onRotate(): void {
    const offsetDeg = (this.data.offsetDeg + 90) % 360;
    this.offsets[this.data.file] = offsetDeg;
    this.setData({ offsetDeg });
    this.render();
    this.buildResult();
  },

  onPrev(): void {
    if (this.data.index === 0) {
      return;
    }
    this.setData({ index: this.data.index - 1 });
    void this.loadCurrent();
  },

  onNext(): void {
    if (this.data.index >= FILES.length - 1) {
      return;
    }
    this.setData({ index: this.data.index + 1 });
    void this.loadCurrent();
  },

  // 汇总成可直接粘回 MODEL_OFFSETS 的文本
  buildResult(): void {
    const lines = FILES.map((file) => {
      const key = file.indexOf("-") >= 0 ? `"${file}"` : file;
      return `  ${key}: ${this.offsets[file] ?? 0},`;
    });
    this.setData({ result: `const MODEL_OFFSETS = {\n${lines.join("\n")}\n};` });
  },

  onCopyResult(): void {
    if (!this.data.result) {
      return;
    }
    wx.setClipboardData({ data: this.data.result });
  },
});
