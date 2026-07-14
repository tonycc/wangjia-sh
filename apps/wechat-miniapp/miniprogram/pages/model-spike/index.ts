// 真机 spike:验证小程序端能否加载真实 glTF 家具模型(sofa.glb)并把贴图上传到 WebGL。
// 解析逻辑(mini-gltf)已在桌面 three@0.108 验证等价官方 GLTFLoader;本页要验的是「小程序胶水」:
//   ① 拿到模型字节(内置文件 / COS)② wx 写临时文件 + scoped TextureLoader 创建贴图(主要风险点)。
import { createScopedThreejs } from "threejs-miniprogram";
import type {
  ThreeCamera,
  ThreeNamespace,
  ThreeObject,
  ThreeRenderer,
  ThreeTexture,
} from "threejs-miniprogram";
import { parseGlb } from "../../lib/gltf/mini-gltf";

// 模型来源:COS 云端模式。把 sofa.glb 传到 COS,直链填到 MODEL_URL。
//   走 wx.downloadFile(适合二进制大文件)→ 需把 COS 域名配进后台「downloadFile 合法域名」白名单;
//   开发者工具里可先勾「不校验合法域名」免配。留空则回退读打包内置文件(体积受主包 2MB 限制)。
const MODEL_URL = "https://wj-control-pic-1255807932.cos.ap-guangzhou.myqcloud.com/spikes/sofa.glb"; // 例:https://your-bucket.cos.ap-xxx.myqcloud.com/models/sofa.glb
const MODEL_PACKAGE_PATH = "assets/sofa.glb";

const EYE_HEIGHT = 1.15;

let texSeq = 0;

// 小程序端贴图工厂:把图字节写临时文件,再用 scoped TextureLoader 加载(真机首验的核心风险)
function makeWxLoadTexture(three: ThreeNamespace) {
  return (bytes: Uint8Array, mime: string): Promise<ThreeTexture> =>
    new Promise((resolve, reject) => {
      const ext = mime.indexOf("png") >= 0 ? "png" : "jpg";
      const filePath = `${wx.env.USER_DATA_PATH}/mgltf_${Date.now()}_${texSeq++}.${ext}`;
      const ab = bytes.slice().buffer as ArrayBuffer;
      wx.getFileSystemManager().writeFile({
        data: ab,
        filePath,
        success: () => {
          // scoped TextureLoader 从本地临时文件建贴图(内部走 canvas.createImage → texImage2D)
          new three.TextureLoader().load(
            filePath,
            (tex) => resolve(tex),
            undefined,
            () => reject(new Error(`贴图加载失败 ${filePath}`)),
          );
        },
        fail: (error) => reject(new Error(`写临时文件失败 ${error.errMsg}`)),
      });
    });
}

function readFileAsArrayBuffer(filePath: string, label: string): Promise<ArrayBuffer> {
  return new Promise((resolve, reject) => {
    wx.getFileSystemManager().readFile({
      filePath,
      success: (res) => resolve(res.data as ArrayBuffer),
      fail: (error) => reject(new Error(`${label} ${error.errMsg}`)),
    });
  });
}

function loadModelBytes(): Promise<ArrayBuffer> {
  if (MODEL_URL) {
    // COS:downloadFile 下到临时文件,再读成 ArrayBuffer(需 downloadFile 域名白名单 / DevTools 免校验)
    return new Promise((resolve, reject) => {
      wx.downloadFile({
        url: MODEL_URL,
        success: (res) => {
          if (res.statusCode !== 200) {
            reject(new Error(`下载模型 HTTP ${res.statusCode}`));
            return;
          }
          resolve(readFileAsArrayBuffer(res.tempFilePath, "读取下载文件失败"));
        },
        fail: (error) => reject(new Error(`下载模型失败 ${error.errMsg}`)),
      });
    });
  }
  return readFileAsArrayBuffer(MODEL_PACKAGE_PATH, "读取内置模型失败");
}

Page({
  data: {
    stage: "init" as "init" | "loading" | "ok" | "failed",
    status: "初始化…",
  },

  three: null as ThreeNamespace | null,
  glRenderer: null as ThreeRenderer | null,
  camera: null as ThreeCamera | null,
  scene: null as ThreeObject | null,
  model: null as ThreeObject | null,
  angle: 0,
  rafTimer: null as number | null,

  onReady(): void {
    wx.createSelectorQuery()
      .in(this)
      .select("#spike-canvas")
      .fields({ node: true, size: true })
      .exec((res) => {
        const result = res[0] as { height: number; node: WechatMiniprogram.Canvas; width: number } | undefined;
        if (!result?.node) {
          this.setData({ stage: "failed", status: "拿不到 canvas 节点" });
          return;
        }
        this.setupThree(result.node, result.width, result.height);
        void this.loadModel();
      });
  },

  onUnload(): void {
    if (this.rafTimer !== null && this.model) {
      // canvas 的 cancelAnimationFrame 通过 canvas.cancelAnimationFrame,这里简单置空即可
      this.rafTimer = null;
    }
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
    const camera = new three.PerspectiveCamera(45, width / height, 0.01, 100);

    const renderer = new three.WebGLRenderer({ alpha: false, antialias: true, canvas: canvasNode });
    renderer.setPixelRatio(pixelRatio);
    renderer.setSize(width, height);
    renderer.setClearColor(0xeef0f2, 1);
    renderer.outputEncoding = three.sRGBEncoding;
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = three.PCFSoftShadowMap;

    scene.add(new three.HemisphereLight(0xeef2ff, 0xe6d8c2, 0.72));
    scene.add(new three.AmbientLight(0xffffff, 0.28));
    const key = new three.DirectionalLight(0xffffff, 0.7);
    key.position.set(3, 6, 4);
    key.castShadow = true;
    key.shadow.mapSize.width = 1024;
    key.shadow.mapSize.height = 1024;
    key.shadow.bias = -0.0005;
    key.shadow.radius = 3;
    const sc = key.shadow.camera;
    sc.left = -3;
    sc.right = 3;
    sc.top = 3;
    sc.bottom = -3;
    sc.near = 0.1;
    sc.far = 20;
    sc.updateProjectionMatrix();
    scene.add(key);

    // 简易地板(接收阴影),让模型「坐」在面上
    const floorGeo = new three.BoxGeometry(8, 0.02, 8);
    const floorMat = new three.MeshStandardMaterial({ color: 0xdfd8cc });
    const floor = new three.Mesh(floorGeo, floorMat);
    floor.position.set(0, -0.01, 0);
    floor.receiveShadow = true;
    scene.add(floor);

    this.three = three;
    this.scene = scene;
    this.camera = camera;
    this.glRenderer = renderer;
    (this as unknown as { canvasNode: WechatMiniprogram.Canvas }).canvasNode = canvasNode;
  },

  async loadModel(): Promise<void> {
    const three = this.three;
    const scene = this.scene;
    if (!three || !scene) {
      return;
    }
    this.setData({ stage: "loading", status: "读取模型…" });
    try {
      const buffer = await loadModelBytes();
      this.setData({ status: `解析中(${Math.round(buffer.byteLength / 1024)}KB)…` });
      const group = await parseGlb(three, buffer, makeWxLoadTexture(three));

      // 落地 + 居中 + 按尺寸取景
      const box = new three.Box3().setFromObject(group);
      const center = box.getCenter(new three.Vector3());
      const size = box.getSize(new three.Vector3());
      group.position.set(-center.x, -box.min.y, -center.z);
      scene.add(group);
      this.model = group;

      const radius = Math.max(size.x, size.z, 0.5);
      const camera = this.camera;
      if (camera) {
        camera.position.set(radius * 1.1, EYE_HEIGHT + size.y * 0.4, radius * 1.7);
        camera.lookAt(0, size.y * 0.45, 0);
      }
      this.setData({ stage: "ok", status: "加载成功 ✅ 单指拖动可转动" });
      this.startLoop();
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      this.setData({ stage: "failed", status: `失败 ❌ ${message}` });
    }
  },

  startLoop(): void {
    const canvasNode = (this as unknown as { canvasNode: WechatMiniprogram.Canvas }).canvasNode;
    const tick = (): void => {
      const { glRenderer, scene, camera, model } = this;
      if (!glRenderer || !scene || !camera) {
        return;
      }
      if (model) {
        this.angle += 0.006;
        model.rotation.set(0, this.angle, 0);
      }
      glRenderer.render(scene, camera);
      this.rafTimer = canvasNode.requestAnimationFrame(tick);
    };
    tick();
  },

  // 单指水平拖动转动模型
  onTouchMove(event: WechatMiniprogram.TouchEvent): void {
    const touch = event.touches[0];
    const last = (this as unknown as { lastX?: number }).lastX;
    if (last != null && this.model) {
      this.angle += (touch.clientX - last) * 0.01;
      this.model.rotation.set(0, this.angle, 0);
    }
    (this as unknown as { lastX?: number }).lastX = touch.clientX;
  },

  onTouchEnd(): void {
    (this as unknown as { lastX?: number }).lastX = undefined;
  },
});
