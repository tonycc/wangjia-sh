// 小程序端 glTF 模型加载器:COS 下载 → mini-gltf 解析 → wx 临时文件建贴图。
// 整条链已在真机 spike(pages/model-spike)验证。按 URL 缓存模型模板,每次摆位取 clone。
import type { ThreeNamespace, ThreeObject, ThreeTexture } from "threejs-miniprogram";
import { parseGlb } from "./mini-gltf";

let texSeq = 0;

// 贴图工厂:图字节写临时文件 → scoped TextureLoader 加载(真机首验的核心风险,已通过)。
// 导出复用:地板贴图也走这条(包内路径直接给 TextureLoader 在真机上不生效)。
export function makeWxLoadTexture(three: ThreeNamespace) {
  return (bytes: Uint8Array, mime: string): Promise<ThreeTexture> =>
    new Promise((resolve, reject) => {
      const ext = mime.indexOf("png") >= 0 ? "png" : "jpg";
      const filePath = `${wx.env.USER_DATA_PATH}/fmodel_${Date.now()}_${texSeq++}.${ext}`;
      wx.getFileSystemManager().writeFile({
        data: bytes.slice().buffer as ArrayBuffer,
        filePath,
        success: () => {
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

// COS(或任意 URL)→ ArrayBuffer:downloadFile 下到临时文件再读(适合二进制大文件)
function downloadArrayBuffer(url: string): Promise<ArrayBuffer> {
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
    }
    return template.then((group) => group.clone());
  }

  clear(): void {
    // 模板的 GL 资源随渲染器 dispose / 页面销毁释放;这里仅清引用,允许 GC
    this.templates.clear();
  }
}
