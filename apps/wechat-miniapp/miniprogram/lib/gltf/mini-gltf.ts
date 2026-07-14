// 极简 GLB → three 解析器(spike 用,覆盖 sofa.glb 这类子集:索引三角、
// POSITION/NORMAL/TANGENT/TEXCOORD_0、MeshStandardMaterial + baseColor/normal/metalRough)。
// 逻辑已在桌面 three@0.108 harness 上用真实 sofa.glb 验证等价于官方 GLTFLoader。
// 环境无关:注入 THREE 命名空间 + loadTexture(bytes, mime) => Promise<Texture>,
// 小程序端 loadTexture 走「wx 写临时文件 + scoped TextureLoader」,是真机首验的风险点。
import type {
  ThreeBufferAttribute,
  ThreeBufferGeometry,
  ThreeNamespace,
  ThreeObject,
  ThreeStandardMaterial,
  ThreeTexture,
} from "threejs-miniprogram";

type LoadTexture = (bytes: Uint8Array, mime: string) => Promise<ThreeTexture>;

type GltfTextureRef = { index: number };
type GltfAccessor = {
  bufferView: number;
  byteOffset?: number;
  componentType: number;
  count: number;
  type: keyof typeof NUM;
};
type GltfBufferView = { byteLength: number; byteOffset?: number; byteStride?: number };
type GltfImage = { bufferView: number; mimeType: string };
type GltfMaterial = {
  alphaMode?: string;
  doubleSided?: boolean;
  normalTexture?: GltfTextureRef;
  pbrMetallicRoughness?: {
    baseColorFactor?: number[];
    baseColorTexture?: GltfTextureRef;
    metallicFactor?: number;
    metallicRoughnessTexture?: GltfTextureRef;
    roughnessFactor?: number;
  };
};
type GltfPrimitive = { attributes: Record<string, number>; indices?: number; material?: number };
type GltfNode = {
  children?: number[];
  matrix?: number[];
  mesh?: number;
  rotation?: number[];
  scale?: number[];
  translation?: number[];
};
type GltfJson = {
  accessors: GltfAccessor[];
  bufferViews: GltfBufferView[];
  images: GltfImage[];
  materials: GltfMaterial[];
  meshes: { primitives: GltfPrimitive[] }[];
  nodes: GltfNode[];
  scene?: number;
  scenes: { nodes: number[] }[];
  textures: { source: number }[];
};

const COMP: Record<number, number> = { 5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4 };
const NUM = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4, MAT4: 16 };
const ATTR_KEY: Record<string, string> = {
  NORMAL: "normal",
  POSITION: "position",
  TANGENT: "tangent",
  TEXCOORD_0: "uv",
};

// 手写 UTF-8 解码(不依赖 TextDecoder,小程序更稳)
function utf8(u8: Uint8Array): string {
  let s = "";
  let i = 0;
  const n = u8.length;
  while (i < n) {
    const c = u8[i++];
    if (c < 0x80) {
      s += String.fromCharCode(c);
    } else if (c < 0xe0) {
      s += String.fromCharCode(((c & 0x1f) << 6) | (u8[i++] & 0x3f));
    } else if (c < 0xf0) {
      s += String.fromCharCode(((c & 0x0f) << 12) | ((u8[i++] & 0x3f) << 6) | (u8[i++] & 0x3f));
    } else {
      let cp = ((c & 0x07) << 18) | ((u8[i++] & 0x3f) << 12) | ((u8[i++] & 0x3f) << 6) | (u8[i++] & 0x3f);
      cp -= 0x10000;
      s += String.fromCharCode(0xd800 + (cp >> 10), 0xdc00 + (cp & 0x3ff));
    }
  }
  return s;
}

function readComp(dv: DataView, p: number, ct: number): number {
  if (ct === 5126) return dv.getFloat32(p, true);
  if (ct === 5125) return dv.getUint32(p, true);
  if (ct === 5123) return dv.getUint16(p, true);
  if (ct === 5121) return dv.getUint8(p);
  if (ct === 5122) return dv.getInt16(p, true);
  return dv.getInt8(p);
}

// 兼容 r108(addAttribute)与新版(setAttribute)
function setAttr(geom: ThreeBufferGeometry, name: string, attr: ThreeBufferAttribute): void {
  const add = geom.setAttribute || geom.addAttribute;
  if (add) add.call(geom, name, attr);
}

export function parseGlb(
  THREE: ThreeNamespace,
  arrayBuffer: ArrayBuffer,
  loadTexture: LoadTexture,
): Promise<ThreeObject> {
  const dv = new DataView(arrayBuffer);
  if (dv.getUint32(0, true) !== 0x46546c67) return Promise.reject(new Error("不是 GLB"));

  let off = 12;
  let json: GltfJson | null = null;
  let binBase = 0;
  while (off < dv.byteLength) {
    const clen = dv.getUint32(off, true);
    const ctype = dv.getUint32(off + 4, true);
    off += 8;
    if (ctype === 0x4e4f534a) {
      json = JSON.parse(utf8(new Uint8Array(arrayBuffer, off, clen))) as GltfJson;
    } else if (ctype === 0x004e4942) {
      binBase = off;
    }
    off += clen;
  }
  if (!json) return Promise.reject(new Error("无 JSON chunk"));
  const g = json;

  // accessor → typed array(按 stride/offset 逐元素读,永远正确)
  function readAccessor(idx: number): Float32Array | Uint32Array | Uint16Array {
    const acc = g.accessors[idx];
    const bv = g.bufferViews[acc.bufferView];
    const numComp = NUM[acc.type];
    const compBytes = COMP[acc.componentType];
    const stride = bv.byteStride || numComp * compBytes;
    const start = binBase + (bv.byteOffset || 0) + (acc.byteOffset || 0);
    const out =
      acc.componentType === 5125
        ? new Uint32Array(acc.count * numComp)
        : acc.componentType === 5123
          ? new Uint16Array(acc.count * numComp)
          : new Float32Array(acc.count * numComp);
    for (let i = 0; i < acc.count; i++) {
      const base = start + i * stride;
      for (let c = 0; c < numComp; c++) out[i * numComp + c] = readComp(dv, base + c * compBytes, acc.componentType);
    }
    return out;
  }

  function imageBytes(imageIdx: number): { mime: string; u8: Uint8Array } {
    const img = g.images[imageIdx];
    const bv = g.bufferViews[img.bufferView];
    return {
      mime: img.mimeType,
      u8: new Uint8Array(arrayBuffer, binBase + (bv.byteOffset || 0), bv.byteLength),
    };
  }

  // 并行加载所有贴图
  const texJobs = (g.textures || []).map((t) => {
    const b = imageBytes(t.source);
    return loadTexture(b.u8, b.mime).then((tex) => {
      tex.flipY = false; // glTF 约定(否则贴图上下颠倒)
      tex.wrapS = THREE.RepeatWrapping;
      tex.wrapT = THREE.RepeatWrapping;
      tex.needsUpdate = true;
      return tex;
    });
  });

  return Promise.all(texJobs).then((textures) => {
    function makeMaterial(mi: number): ThreeStandardMaterial {
      const m = g.materials[mi] || {};
      const pbr = m.pbrMetallicRoughness || {};
      const mat = new THREE.MeshStandardMaterial({
        metalness: pbr.metallicFactor != null ? pbr.metallicFactor : 1,
        roughness: pbr.roughnessFactor != null ? pbr.roughnessFactor : 1,
        side: m.doubleSided ? THREE.DoubleSide : THREE.FrontSide,
      });
      if (pbr.baseColorFactor) {
        // 无贴图时靠 baseColorFactor 定色(dining_set/donna 等);带 alpha 则透明(玻璃件)
        const f = pbr.baseColorFactor;
        mat.color.setRGB(f[0], f[1], f[2]);
        if (f[3] != null && (f[3] < 1 || m.alphaMode === "BLEND")) {
          mat.transparent = true;
          mat.opacity = f[3];
        }
      }
      if (pbr.baseColorTexture) {
        const bc = textures[pbr.baseColorTexture.index];
        bc.encoding = THREE.sRGBEncoding; // 颜色贴图走 sRGB
        mat.map = bc;
      }
      if (pbr.metallicRoughnessTexture) {
        const mr = textures[pbr.metallicRoughnessTexture.index];
        mat.metalnessMap = mr; // glTF:B=金属,G=粗糙
        mat.roughnessMap = mr;
      }
      if (m.normalTexture) mat.normalMap = textures[m.normalTexture.index]; // 线性,配 TANGENT
      mat.needsUpdate = true;
      return mat;
    }

    // 节点树 → 每个 mesh 实例的世界矩阵
    function nodeMatrix(n: GltfNode) {
      const m = new THREE.Matrix4();
      if (n.matrix) {
        m.fromArray(n.matrix);
      } else {
        m.compose(
          new THREE.Vector3().fromArray(n.translation || [0, 0, 0]),
          new THREE.Quaternion().fromArray(n.rotation || [0, 0, 0, 1]),
          new THREE.Vector3().fromArray(n.scale || [1, 1, 1]),
        );
      }
      return m;
    }
    const instances: { matrix: ReturnType<typeof nodeMatrix>; mesh: number }[] = [];
    function walk(idx: number, parent: ReturnType<typeof nodeMatrix>): void {
      const n = g.nodes[idx];
      const world = new THREE.Matrix4().multiplyMatrices(parent, nodeMatrix(n));
      if (n.mesh != null) instances.push({ matrix: world, mesh: n.mesh });
      (n.children || []).forEach((c) => walk(c, world));
    }
    g.scenes[g.scene || 0].nodes.forEach((r) => walk(r, new THREE.Matrix4()));

    const group = new THREE.Group();
    instances.forEach((inst) => {
      g.meshes[inst.mesh].primitives.forEach((prim) => {
        const geom = new THREE.BufferGeometry();
        Object.keys(prim.attributes).forEach((a) => {
          const key = ATTR_KEY[a];
          if (!key) return;
          const accIdx = prim.attributes[a];
          setAttr(geom, key, new THREE.BufferAttribute(readAccessor(accIdx), NUM[g.accessors[accIdx].type]));
        });
        if (prim.indices != null) geom.setIndex(new THREE.BufferAttribute(readAccessor(prim.indices), 1));
        const mesh = new THREE.Mesh(geom, makeMaterial(prim.material ?? 0));
        inst.matrix.decompose(mesh.position, mesh.quaternion, mesh.scale);
        mesh.castShadow = true;
        mesh.receiveShadow = true;
        group.add(mesh);
      });
    });
    return group;
  });
}
