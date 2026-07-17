// 小程序端 glTF 模型加载器:COS 下载 → mini-gltf 解析 → wx 临时文件建贴图。
// 整条链已在真机 spike(pages/model-spike)验证。按 URL 缓存模型模板,每次摆位取 clone。
import type { ThreeNamespace, ThreeObject, ThreeTexture } from "threejs-miniprogram";
import { parseGlb } from "./mini-gltf";

let texSeq = 0;

// 开发者工具判定:其 __usr__ 静态服务读不了刚写入的临时文件(500),
// 贴图直接走 data URL,不浪费一次注定失败的请求。真机行为不变。
const isDevtools = (() => {
  try {
    return wx.getDeviceInfo().platform === "devtools";
  } catch {
    try {
      return wx.getSystemInfoSync().platform === "devtools";
    } catch {
      return false;
    }
  }
})();

// 贴图工厂:图字节写临时文件 → scoped TextureLoader 加载(真机首验的核心风险,已通过)。
// 导出复用:地板贴图也走这条(包内路径直接给 TextureLoader 在真机上不生效)。
export function makeWxLoadTexture(three: ThreeNamespace) {
  return (bytes: Uint8Array, mime: string): Promise<ThreeTexture> =>
    new Promise((resolve, reject) => {
      const ext = mime.indexOf("png") >= 0 ? "png" : "jpg";
      const filePath = `${wx.env.USER_DATA_PATH}/fmodel_${Date.now()}_${texSeq++}.${ext}`;
      // 兜底:开发者工具的 __usr__ 静态服务对刚写入的临时文件可能 500(真机无此问题),
      // 退而用 data URL 直载(内存换可用;真机若不支持也不会比直接失败更差)
      const loadAsDataUrl = (): void => {
        const base64 = wx.arrayBufferToBase64(bytes.slice().buffer as ArrayBuffer);
        new three.TextureLoader().load(
          `data:${mime};base64,${base64}`,
          (tex) => resolve(tex),
          undefined,
          () => reject(new Error(`贴图加载失败(临时文件与 data URL 均不可用)`)),
        );
      };
      if (isDevtools) {
        loadAsDataUrl();
        return;
      }
      wx.getFileSystemManager().writeFile({
        data: bytes.slice().buffer as ArrayBuffer,
        filePath,
        success: () => {
          new three.TextureLoader().load(
            filePath,
            (tex) => resolve(tex),
            undefined,
            () => loadAsDataUrl(),
          );
        },
        fail: () => loadAsDataUrl(),
      });
    });
}

// COS(或任意 URL)→ ArrayBuffer。
// 首选 wx.request(responseType=arraybuffer):不经文件系统,开发者工具与真机都可用;
// 失败(如 request 域名未加白名单)回退 downloadFile 读临时文件——该路径在真机 spike 验证过,
// 但开发者工具的临时文件是 http://tmp/ URL,FileSystemManager 读不了,所以只作兜底。
function downloadArrayBuffer(url: string): Promise<ArrayBuffer> {
  return new Promise((resolve, reject) => {
    wx.request({
      url,
      responseType: "arraybuffer",
      success: (res) => {
        if (res.statusCode === 200 && res.data) {
          resolve(res.data as ArrayBuffer);
          return;
        }
        void viaDownloadFile(url).then(resolve, reject);
      },
      fail: () => {
        void viaDownloadFile(url).then(resolve, reject);
      },
    });
  });
}

// 兜底:downloadFile 下到临时文件再读(适合二进制大文件;真机返回 wxfile:// 可读,
// 开发者工具返回 http://tmp/ 读不了——那时上层应已被 wx.request 路径命中)
function viaDownloadFile(url: string): Promise<ArrayBuffer> {
  return new Promise((resolve, reject) => {
    wx.downloadFile({
      url,
      success: (res) => {
        if (res.statusCode !== 200) {
          reject(new Error(`下载模型 HTTP ${res.statusCode}`));
          return;
        }
        wx.getFileSystemManager().readFile({
          filePath: res.tempFilePath,
          success: (r) => resolve(r.data as ArrayBuffer),
          fail: (error) => reject(new Error(`读取下载文件失败 ${error.errMsg}`)),
        });
      },
      fail: (error) => reject(new Error(`下载模型失败 ${error.errMsg}`)),
    });
  });
}

// 模型模板缓存(按 URL):同一模型只下载+解析一次,每次摆位取 clone(几何/材质共享)。
export class FurnitureModelCache {
  private readonly templates = new Map<string, Promise<ThreeObject>>();
  private readonly three: ThreeNamespace;

  constructor(three: ThreeNamespace) {
    this.three = three;
  }

  // 取模型模板的克隆(可安全放进场景做变换,不影响缓存模板)
  loadClone(url: string): Promise<ThreeObject> {
    let template = this.templates.get(url);
    if (!template) {
      template = downloadArrayBuffer(url).then((buffer) =>
        parseGlb(this.three, buffer, makeWxLoadTexture(this.three)),
      );
      this.templates.set(url, template);
      // 加载失败不留缓存:一次网络抖动不应让该模型在组件生命周期内永久不可用
      template.catch(() => this.templates.delete(url));
    }
    return template.then((group) => group.clone());
  }

  clear(): void {
    // 模板的 GL 资源随渲染器 dispose / 页面销毁释放;这里仅清引用,允许 GC
    this.templates.clear();
  }
}
