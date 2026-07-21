import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";

function installPageOfflineGuard() {
  const allowedOrigin = window.location.origin;
  const nativeFetch = window.fetch.bind(window);
  const NativeXMLHttpRequest = window.XMLHttpRequest;
  window.fetch = (input, init) => {
    const raw = typeof input === "string" ? input : input?.url;
    const url = new URL(raw || "/", window.location.href);
    if (url.origin !== allowedOrigin) {
      throw new Error(`offline mode forbids fetch to ${url.href}`);
    }
    return nativeFetch(input, init);
  };
  window.XMLHttpRequest = class OfflineXMLHttpRequest extends NativeXMLHttpRequest {
    open(method, url, ...rest) {
      const target = new URL(url || "/", window.location.href);
      if (target.origin !== allowedOrigin) {
        throw new Error(`offline mode forbids XMLHttpRequest to ${target.href}`);
      }
      return super.open(method, url, ...rest);
    }
  };
  window.WebSocket = class OfflineWebSocket {
    constructor(url) {
      throw new Error(`offline mode forbids WebSocket to ${url}`);
    }
  };
}

function kindColor(kind) {
  const map = {
    floor: 0x8c6b47,
    wall_solid: 0xd1ccc2,
    opening_proxy: 0x8cb8d9,
    furniture_proxy: 0x73665c,
    structure_proxy: 0x999999,
    ceiling: 0xe8e4dc,
    default: 0x808080,
  };
  return map[kind] ?? map.default;
}

function horizontalToVerticalFov(hFovDeg, aspect) {
  const h = THREE.MathUtils.degToRad(hFovDeg);
  const v = 2 * Math.atan(Math.tan(h * 0.5) / aspect);
  return THREE.MathUtils.radToDeg(v);
}

function normalizeNodeName(name) {
  // Three's GLTFLoader strips ':' from node names (floor:room → floorroom).
  return String(name || "")
    .split(".")[0]
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "");
}

function matchInstanceId(name, metaByInstance) {
  const raw = String(name || "");
  const base = raw.split(".")[0];
  if (metaByInstance[base]) return base;
  if (metaByInstance[raw]) return raw;
  const needle = normalizeNodeName(raw);
  if (!needle) return null;
  for (const key of Object.keys(metaByInstance)) {
    if (normalizeNodeName(key) === needle) return key;
  }
  return null;
}

function tagObject(obj, job) {
  const metaByInstance = Object.fromEntries(
    (job.instances || []).map((row) => [row.instance_id, row]),
  );
  obj.traverse((node) => {
    if (!node.isMesh) return;
    const instId =
      matchInstanceId(node.name, metaByInstance) ||
      matchInstanceId(node.parent?.name, metaByInstance);
    if (!instId) {
      node.userData.spike_instance_code = 0;
      node.userData.spike_semantic_code = 0;
      node.userData.spike_kind = "default";
      return;
    }
    const row = metaByInstance[instId];
    node.userData.spike_instance_id = instId;
    node.userData.spike_semantic_id = row.semantic_id;
    node.userData.spike_kind = row.kind_detail || row.kind || "default";
    node.userData.spike_instance_code = job.instance_id_to_code[instId] || 0;
    node.userData.spike_semantic_code = job.semantic_id_to_code[row.semantic_id] || 0;
  });
}

function loadTexture(textureLoader, url, { srgb = false } = {}) {
  return new Promise((resolve) => {
    textureLoader.load(
      url,
      (tex) => {
        tex.flipY = false;
        tex.wrapS = THREE.RepeatWrapping;
        tex.wrapT = THREE.RepeatWrapping;
        if (srgb) tex.colorSpace = THREE.SRGBColorSpace;
        resolve(tex);
      },
      undefined,
      () => resolve(null),
    );
  });
}

async function applyPbrMaterials(root, job, textureLoader) {
  const cache = new Map();
  const pending = [];
  root.traverse((node) => {
    if (!node.isMesh) return;
    const kind = node.userData.spike_kind || "default";
    if (kind === "furniture_lod") return;
    if (!cache.has(kind)) {
      const mat = new THREE.MeshStandardMaterial({
        color: kindColor(kind),
        roughness: 0.55,
        metalness: 0.0,
      });
      const maps = (job.pbr_maps_by_kind || {})[kind] || {};
      if (maps.basecolor?.url) {
        pending.push(
          loadTexture(textureLoader, maps.basecolor.url, { srgb: true }).then((tex) => {
            if (tex) mat.map = tex;
          }),
        );
      } else if ((job.pbr_basecolor_by_kind || {})[kind]) {
        pending.push(
          loadTexture(textureLoader, `/pbr/${encodeURIComponent(kind)}`, {
            srgb: true,
          }).then((tex) => {
            if (tex) mat.map = tex;
          }),
        );
      }
      if (maps.normal?.url) {
        pending.push(
          loadTexture(textureLoader, maps.normal.url).then((tex) => {
            if (tex) mat.normalMap = tex;
          }),
        );
      }
      if (maps.roughness?.url) {
        pending.push(
          loadTexture(textureLoader, maps.roughness.url).then((tex) => {
            if (tex) {
              mat.roughnessMap = tex;
              mat.roughness = 1.0;
            }
          }),
        );
      }
      if (maps.metallic?.url) {
        pending.push(
          loadTexture(textureLoader, maps.metallic.url).then((tex) => {
            if (tex) {
              mat.metalnessMap = tex;
              mat.metalness = 1.0;
            }
          }),
        );
      }
      if (maps.ao?.url) {
        pending.push(
          loadTexture(textureLoader, maps.ao.url).then((tex) => {
            if (tex) mat.aoMap = tex;
          }),
        );
      }
      cache.set(kind, mat);
    }
    node.material = cache.get(kind);
  });
  await Promise.all(pending);
  for (const mat of cache.values()) {
    mat.needsUpdate = true;
  }
}

function tagFurnitureLod(lodRoot, row, job) {
  lodRoot.traverse((node) => {
    if (!node.isMesh) return;
    if (node.geometry) node.geometry.computeVertexNormals();
    node.userData.spike_instance_id = row.instance_id;
    node.userData.spike_semantic_id = row.semantic_id;
    node.userData.spike_kind = "furniture_lod";
    node.userData.spike_instance_code = job.instance_id_to_code[row.instance_id] || 0;
    node.userData.spike_semantic_code = job.semantic_id_to_code[row.semantic_id] || 0;
  });
}

function proxyMapByInstance(root) {
  const out = new Map();
  root.traverse((node) => {
    if (!node.isMesh) return;
    if (node.userData.spike_kind !== "furniture_proxy") return;
    const instId = node.userData.spike_instance_id;
    if (instId && !out.has(instId)) out.set(instId, node);
  });
  return out;
}

async function replaceFurnitureWithLods(root, job, loader) {
  if (job.enable_furniture_lod === false) {
    return { replaced: 0, skipped: 0, disabled: true };
  }
  const proxies = proxyMapByInstance(root);
  let replaced = 0;
  let skipped = 0;
  const details = [];
  for (const row of job.instances || []) {
    if (row.kind !== "furniture" || !row.asset_url) continue;
    try {
      if (!Array.isArray(row.source_to_world_matrix) || row.source_to_world_matrix.length !== 16) {
        throw new Error(`missing frozen source_to_world_matrix for ${row.instance_id}`);
      }
      const gltf = await loader.loadAsync(row.asset_url);
      const lod = gltf.scene;
      tagFurnitureLod(lod, row, job);
      lod.matrixAutoUpdate = false;
      lod.matrix.fromArray(row.source_to_world_matrix);
      root.add(lod);
      root.updateMatrixWorld(true);
      const proxy = proxies.get(row.instance_id);
      if (proxy) proxy.visible = false;
      replaced += 1;
      details.push({
        instance_id: row.instance_id,
        status: "replaced",
        matrix_rule: "frozen_source_to_world",
      });
    } catch (err) {
      skipped += 1;
      const detail = {
        instance_id: row.instance_id,
        status: "load_failed",
        error: String(err && err.message ? err.message : err),
      };
      details.push(detail);
      if (row.required) {
        throw new Error(`required furniture failed: ${JSON.stringify(detail)}`);
      }
    }
  }
  return { replaced, skipped, details };
}

function makeIdMaterial(code) {
  // Store integer code as float in R (FloatType RT) — avoids sRGB/byte packing.
  return new THREE.ShaderMaterial({
    toneMapped: false,
    side: THREE.DoubleSide,
    uniforms: { uCode: { value: code } },
    vertexShader: `
      void main() {
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }
    `,
    fragmentShader: `
      uniform float uCode;
      void main() {
        gl_FragColor = vec4(uCode, 0.0, 0.0, 1.0);
      }
    `,
  });
}

function applyEmissionIds(root, codeAttr) {
  root.traverse((node) => {
    if (!node.isMesh) return;
    const code = Number(node.userData[codeAttr] || 0);
    node.material = makeIdMaterial(code);
  });
}

function makeDepthMaterial() {
  return new THREE.ShaderMaterial({
    side: THREE.DoubleSide,
    uniforms: {
      cameraNear: { value: 0.1 },
      cameraFar: { value: 50.0 },
    },
    vertexShader: `
      varying float vViewZ;
      void main() {
        vec4 viewPos = modelViewMatrix * vec4(position, 1.0);
        vViewZ = -viewPos.z;
        gl_Position = projectionMatrix * viewPos;
      }
    `,
    fragmentShader: `
      varying float vViewZ;
      void main() {
        float z = vViewZ;
        gl_FragColor = vec4(z, z, z, 1.0);
      }
    `,
  });
}

function makeNormalMaterial() {
  // Face normals from screen-space derivatives avoid smoothed vertex normals
  // drifting several degrees off analytical wall planes.
  return new THREE.ShaderMaterial({
    side: THREE.DoubleSide,
    vertexShader: `
      varying vec3 vWorldPos;
      void main() {
        vec4 worldPos = modelMatrix * vec4(position, 1.0);
        vWorldPos = worldPos.xyz;
        gl_Position = projectionMatrix * viewMatrix * worldPos;
      }
    `,
    fragmentShader: `
      varying vec3 vWorldPos;
      void main() {
        vec3 n = normalize(cross(dFdx(vWorldPos), dFdy(vWorldPos)));
        // Face the camera so DoubleSide backfaces keep outward wall normals.
        vec3 viewDir = normalize(cameraPosition - vWorldPos);
        if (dot(n, viewDir) < 0.0) n = -n;
        gl_FragColor = vec4(n * 0.5 + 0.5, 1.0);
      }
    `,
  });
}

function canvasToPngBase64(renderer) {
  const dataUrl = renderer.domElement.toDataURL("image/png");
  return dataUrl.replace(/^data:image\/png;base64,/, "");
}

function readFloatTarget(renderer, target, width, height, channels, camera = null, depthMask = null) {
  const buf = new Float32Array(width * height * 4);
  renderer.readRenderTargetPixels(target, 0, 0, width, height, buf);
  // WebGL origin is bottom-left; flip to top-left
  const out = channels === 1 ? new Float32Array(width * height) : new Float32Array(width * height * 3);
  const m = camera ? camera.matrixWorld.elements : null;
  for (let y = 0; y < height; y++) {
    const srcY = height - 1 - y;
    for (let x = 0; x < width; x++) {
      const si = (srcY * width + x) * 4;
      const diPix = y * width + x;
      if (channels === 1) {
        const v = buf[si];
        out[diPix] = Number.isFinite(v) && v > 0 ? v : -1;
      } else {
        const di = diPix * 3;
        if (depthMask && !(depthMask[diPix] > 0)) {
          out[di] = 0;
          out[di + 1] = 0;
          out[di + 2] = 0;
          continue;
        }
        let vx = buf[si];
        let vy = buf[si + 1];
        let vz = buf[si + 2];
        if (!Number.isFinite(vx) || !Number.isFinite(vy) || !Number.isFinite(vz)) {
          out[di] = 0;
          out[di + 1] = 0;
          out[di + 2] = 0;
          continue;
        }
        // decode view-space normal from [0,1] encoding
        vx = vx * 2 - 1;
        vy = vy * 2 - 1;
        vz = vz * 2 - 1;
        let nx = vx;
        let ny = vy;
        let nz = vz;
        if (m) {
          nx = m[0] * vx + m[4] * vy + m[8] * vz;
          ny = m[1] * vx + m[5] * vy + m[9] * vz;
          nz = m[2] * vx + m[6] * vy + m[10] * vz;
        }
        const len = Math.hypot(nx, ny, nz);
        if (len > 1e-6) {
          out[di] = nx / len;
          out[di + 1] = ny / len;
          out[di + 2] = nz / len;
        } else {
          out[di] = 0;
          out[di + 1] = 0;
          out[di + 2] = 0;
        }
      }
    }
  }
  return out;
}

function readByteNormalTarget(renderer, target, width, height, camera, depthMask) {
  const buf = new Uint8Array(width * height * 4);
  renderer.readRenderTargetPixels(target, 0, 0, width, height, buf);
  const out = new Float32Array(width * height * 3);
  const m = camera.matrixWorld.elements;
  for (let y = 0; y < height; y++) {
    const srcY = height - 1 - y;
    for (let x = 0; x < width; x++) {
      const diPix = y * width + x;
      const di = diPix * 3;
      if (!(depthMask[diPix] > 0)) {
        out[di] = 0;
        out[di + 1] = 0;
        out[di + 2] = 0;
        continue;
      }
      const si = (srcY * width + x) * 4;
      const vx = (buf[si] / 255) * 2 - 1;
      const vy = (buf[si + 1] / 255) * 2 - 1;
      const vz = (buf[si + 2] / 255) * 2 - 1;
      const nx = m[0] * vx + m[4] * vy + m[8] * vz;
      const ny = m[1] * vx + m[5] * vy + m[9] * vz;
      const nz = m[2] * vx + m[6] * vy + m[10] * vz;
      const len = Math.hypot(nx, ny, nz);
      if (len > 1e-6) {
        out[di] = nx / len;
        out[di + 1] = ny / len;
        out[di + 2] = nz / len;
      } else {
        out[di] = 0;
        out[di + 1] = 0;
        out[di + 2] = 0;
      }
    }
  }
  return out;
}

function readIdTarget(renderer, target, width, height) {
  const buf = new Float32Array(width * height * 4);
  renderer.readRenderTargetPixels(target, 0, 0, width, height, buf);
  const out = new Uint32Array(width * height);
  for (let y = 0; y < height; y++) {
    const srcY = height - 1 - y;
    for (let x = 0; x < width; x++) {
      const si = (srcY * width + x) * 4;
      const code = buf[si];
      out[y * width + x] =
        Number.isFinite(code) && code > 0.5 ? Math.round(code) : 0;
    }
  }
  return out;
}

function float32ToBase64(arr) {
  const bytes = new Uint8Array(arr.buffer, arr.byteOffset, arr.byteLength);
  let bin = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    bin += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(bin);
}

function u32ToBase64(arr) {
  const bytes = new Uint8Array(arr.buffer, arr.byteOffset, arr.byteLength);
  let bin = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    bin += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(bin);
}

async function main() {
  installPageOfflineGuard();
  const job = await (await fetch("/job.json")).json();
  const width = job.camera.width_px;
  const height = job.camera.height_px;
  const aspect = width / height;
  const timings = {};

  const t0 = performance.now();
  const renderer = new THREE.WebGLRenderer({
    antialias: false,
    alpha: false,
    preserveDrawingBuffer: true,
    powerPreference: "high-performance",
  });
  if (!renderer.capabilities.isWebGL2) {
    throw new Error("WebGL2 required");
  }
  renderer.setSize(width, height, false);
  renderer.setPixelRatio(1);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.6 * Number(job.lighting.exposure || 1.0);
  document.body.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x101012);

  const vFov = horizontalToVerticalFov(job.camera.horizontal_fov_deg, aspect);
  const camera = new THREE.PerspectiveCamera(vFov, aspect, job.camera.near_m, job.camera.far_m);
  camera.position.set(job.camera.eye.x, job.camera.eye.y, job.camera.eye.z);
  camera.up.set(job.camera.up.x, job.camera.up.y, job.camera.up.z);
  camera.lookAt(job.camera.target.x, job.camera.target.y, job.camera.target.z);

  const hemi = new THREE.HemisphereLight(0xf8f8ff, 0x4a3724, 0.85);
  scene.add(hemi);
  const key = new THREE.DirectionalLight(0xffffff, 2.2 * Number(job.lighting.exposure || 1));
  key.position.set(2.5, 4.0, 1.5);
  scene.add(key);
  timings.init_ms = performance.now() - t0;

  const t1 = performance.now();
  const loader = new GLTFLoader();
  const gltf = await loader.loadAsync("/assets/preview.glb");
  const root = gltf.scene;
  root.traverse((node) => {
    if (node.isMesh && node.geometry) {
      // Preview GLBs may omit normals; MeshNormalMaterial/normalMatrix need them.
      node.geometry.computeVertexNormals();
    }
  });
  tagObject(root, job);
  const lodStats = await replaceFurnitureWithLods(root, job, loader);
  const tagDebug = {
    mesh_count: 0,
    tagged_count: 0,
    samples: [],
    mesh_names: [],
    instance_keys: Object.keys(
      Object.fromEntries((job.instances || []).map((row) => [row.instance_id, row])),
    ).slice(0, 20),
  };
  root.traverse((node) => {
    if (!node.isMesh) return;
    tagDebug.mesh_count += 1;
    if (tagDebug.mesh_names.length < 20) {
      tagDebug.mesh_names.push({
        name: node.name,
        parent: node.parent?.name || null,
        grandparent: node.parent?.parent?.name || null,
      });
    }
    const code = Number(node.userData.spike_semantic_code || 0);
    if (code > 0) {
      tagDebug.tagged_count += 1;
      if (tagDebug.samples.length < 8) {
        tagDebug.samples.push({
          name: node.name,
          parent: node.parent?.name || null,
          semantic_code: code,
          instance_code: Number(node.userData.spike_instance_code || 0),
        });
      }
    }
  });
  scene.add(root);
  timings.import_ms = performance.now() - t1;

  const textureLoader = new THREE.TextureLoader();
  const t2 = performance.now();
  await applyPbrMaterials(root, job, textureLoader);
  renderer.render(scene, camera);
  const pbr_png_base64 = canvasToPngBase64(renderer);
  timings.pbr_ms = performance.now() - t2;

  const floatTarget = new THREE.WebGLRenderTarget(width, height, {
    type: THREE.FloatType,
    format: THREE.RGBAFormat,
    magFilter: THREE.NearestFilter,
    minFilter: THREE.NearestFilter,
    depthBuffer: true,
    colorSpace: THREE.NoColorSpace,
  });
  const byteTarget = new THREE.WebGLRenderTarget(width, height, {
    type: THREE.UnsignedByteType,
    format: THREE.RGBAFormat,
    magFilter: THREE.NearestFilter,
    minFilter: THREE.NearestFilter,
    depthBuffer: true,
    colorSpace: THREE.NoColorSpace,
  });

  const t3 = performance.now();
  const depthMat = makeDepthMaterial();
  depthMat.uniforms.cameraNear.value = job.camera.near_m;
  depthMat.uniforms.cameraFar.value = job.camera.far_m;
  scene.overrideMaterial = depthMat;
  renderer.setRenderTarget(floatTarget);
  renderer.setClearColor(0x000000, 0);
  renderer.clear();
  renderer.render(scene, camera);
  const depth = readFloatTarget(renderer, floatTarget, width, height, 1);
  timings.depth_ms = performance.now() - t3;

  const t4 = performance.now();
  const normalMat = makeNormalMaterial();
  scene.overrideMaterial = normalMat;
  renderer.setRenderTarget(floatTarget);
  renderer.setClearColor(0x000000, 0);
  renderer.clear();
  renderer.render(scene, camera);
  // Shader already wrote world normals as n*0.5+0.5; decode + depth-mask.
  const normal = readFloatTarget(renderer, floatTarget, width, height, 3, null, depth);
  timings.normal_ms = performance.now() - t4;

  const t5 = performance.now();
  scene.overrideMaterial = null;
  scene.background = new THREE.Color(0x000000);
  applyEmissionIds(root, "spike_semantic_code");
  renderer.setRenderTarget(floatTarget);
  renderer.setClearColor(0x000000, 0);
  renderer.clear();
  renderer.render(scene, camera);
  const semantic = readIdTarget(renderer, floatTarget, width, height);
  let nonzeroId = 0;
  let maxId = 0;
  for (let i = 0; i < semantic.length; i++) {
    if (semantic[i] > 0) {
      nonzeroId += 1;
      if (semantic[i] > maxId) maxId = semantic[i];
    }
  }
  tagDebug.id_nonzero = nonzeroId;
  tagDebug.id_max = maxId;
  timings.semantic_ms = performance.now() - t5;

  const t6 = performance.now();
  applyEmissionIds(root, "spike_instance_code");
  renderer.clear();
  renderer.render(scene, camera);
  const instance = readIdTarget(renderer, floatTarget, width, height);
  timings.instance_ms = performance.now() - t6;

  renderer.setRenderTarget(null);

  const gl = renderer.getContext();
  window.__SPIKE_RESULT__ = {
    ok: true,
    webgl2: true,
    vendor: gl.getParameter(gl.VENDOR),
    renderer: gl.getParameter(gl.RENDERER),
    timings_ms: timings,
    tag_debug: tagDebug,
    lod_stats: lodStats,
    width_px: width,
    height_px: height,
    files: {
      "pbr_base.png": pbr_png_base64,
      "depth-f32le.bin": float32ToBase64(depth),
      "normal-world-f32le.bin": float32ToBase64(normal),
      "semantic-u32le.bin": u32ToBase64(semantic),
      "instance-u32le.bin": u32ToBase64(instance),
    },
  };
  document.title = "SPIKE_DONE";
}

main().catch((err) => {
  window.__SPIKE_RESULT__ = {
    ok: false,
    error: String(err && err.stack ? err.stack : err),
  };
  document.title = "SPIKE_FAIL";
});
