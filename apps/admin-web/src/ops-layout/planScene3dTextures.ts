import * as THREE from "three";

export interface FloorTextureSet {
  wood: THREE.CanvasTexture | null;
  tile: THREE.CanvasTexture | null;
  default: THREE.CanvasTexture | null;
  contactGlow: THREE.CanvasTexture | null;
  dispose: () => void;
}

function createCanvas(size: number): [HTMLCanvasElement, CanvasRenderingContext2D] | null {
  if (typeof document === "undefined") return null;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  return [canvas, ctx];
}

function configureSeamlessTexture(
  canvas: HTMLCanvasElement,
  tileWorldMeters: number,
): THREE.CanvasTexture {
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  tex.repeat.set(1 / tileWorldMeters, 1 / tileWorldMeters);
  tex.needsUpdate = true;
  return tex;
}

/**
 * 温润浓郁的蜂蜜橡木长条地板（对标参考图卧室木地板质感）。
 */
function createWoodTexture(): THREE.CanvasTexture | null {
  const pair = createCanvas(512);
  if (!pair) return null;
  const [canvas, ctx] = pair;
  const size = 512;

  ctx.fillStyle = "#c8a782";
  ctx.fillRect(0, 0, size, size);

  const plankCount = 12;
  const plankH = size / plankCount;
  const shades = [
    "#c9a984",
    "#c29f79",
    "#cea983",
    "#bfa07c",
    "#caa882",
    "#c5a37d",
    "#cca985",
    "#be9c76",
    "#c8a781",
    "#c3a17b",
    "#cda982",
    "#c19e78",
  ];

  for (let i = 0; i < plankCount; i += 1) {
    const y = i * plankH;
    ctx.fillStyle = shades[i % shades.length];
    ctx.fillRect(0, y, size, plankH);

    // 细腻木纹纤维
    ctx.strokeStyle = "rgba(104, 72, 42, 0.14)";
    ctx.lineWidth = 1;
    for (let g = 0; g < 5; g += 1) {
      const gy = y + ((g + 0.5) / 5) * plankH;
      ctx.beginPath();
      ctx.moveTo(0, gy);
      ctx.bezierCurveTo(
        size * 0.32,
        gy + ((i + g) % 2 === 0 ? 1.5 : -1.5),
        size * 0.68,
        gy + ((i + g) % 2 === 0 ? -1.5 : 1.5),
        size,
        gy,
      );
      ctx.stroke();
    }

    // 错缝短接缝
    const jointX = ((i * 173 + 75) % (size - 80)) + 40;
    ctx.strokeStyle = "rgba(96, 68, 40, 0.34)";
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(jointX, y);
    ctx.lineTo(jointX, y + plankH);
    ctx.stroke();

    // 长边板缝
    ctx.strokeStyle = "rgba(96, 68, 40, 0.32)";
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(size, y);
    ctx.stroke();
  }

  return configureSeamlessTexture(canvas, 1.8);
}

/**
 * 800×800 柔光浅米白大砖（对标参考图客餐厅/走廊地砖）。
 */
function createLargeBeigeTileTexture(): THREE.CanvasTexture | null {
  const pair = createCanvas(512);
  if (!pair) return null;
  const [canvas, ctx] = pair;
  const size = 512;

  ctx.fillStyle = "#e8e1d5";
  ctx.fillRect(0, 0, size, size);

  const half = size / 2;
  const cellColors = ["#eae3d8", "#e6dfd2", "#e8e1d5", "#ebe5da"];
  for (let row = 0; row < 2; row += 1) {
    for (let col = 0; col < 2; col += 1) {
      const x = col * half;
      const y = row * half;
      ctx.fillStyle = cellColors[row * 2 + col];
      ctx.fillRect(x, y, half, half);

      const grad = ctx.createLinearGradient(x, y, x + half, y + half);
      grad.addColorStop(0, "rgba(255, 255, 255, 0.12)");
      grad.addColorStop(0.5, "rgba(180, 168, 150, 0.08)");
      grad.addColorStop(1, "rgba(255, 255, 255, 0.08)");
      ctx.fillStyle = grad;
      ctx.fillRect(x, y, half, half);
    }
  }

  // 清晰柔和的浅暖灰砖缝
  ctx.strokeStyle = "#cbc3b6";
  ctx.lineWidth = 2.2;
  ctx.beginPath();
  ctx.moveTo(0, 0);
  ctx.lineTo(size, 0);
  ctx.moveTo(0, half);
  ctx.lineTo(size, half);
  ctx.moveTo(0, 0);
  ctx.lineTo(0, size);
  ctx.moveTo(half, 0);
  ctx.lineTo(half, size);
  ctx.stroke();

  return configureSeamlessTexture(canvas, 1.6);
}

/**
 * 厨卫与阳台清爽哑光浅灰砖。
 */
function createCoolGreyTileTexture(): THREE.CanvasTexture | null {
  const pair = createCanvas(512);
  if (!pair) return null;
  const [canvas, ctx] = pair;
  const size = 512;

  ctx.fillStyle = "#d5d3cd";
  ctx.fillRect(0, 0, size, size);

  const cells = 2;
  const step = size / cells;
  const shades = ["#d7d5cf", "#d2d0ca", "#d4d2cc", "#d9d7d1"];
  for (let r = 0; r < cells; r += 1) {
    for (let c = 0; c < cells; c += 1) {
      ctx.fillStyle = shades[r * cells + c];
      ctx.fillRect(c * step, r * step, step, step);
    }
  }

  ctx.strokeStyle = "#b8b6af";
  ctx.lineWidth = 2.2;
  for (let i = 0; i < cells; i += 1) {
    const pos = i * step;
    ctx.beginPath();
    ctx.moveTo(0, pos);
    ctx.lineTo(size, pos);
    ctx.moveTo(pos, 0);
    ctx.lineTo(pos, size);
    ctx.stroke();
  }

  return configureSeamlessTexture(canvas, 0.9);
}

/**
 * 柔和的贴地环境光遮蔽（AO）渐变贴图，用于家具底部与墙体接地，消除悬浮感。
 */
function createContactOcclusionTexture(): THREE.CanvasTexture | null {
  const pair = createCanvas(256);
  if (!pair) return null;
  const [canvas, ctx] = pair;
  const size = 256;
  ctx.clearRect(0, 0, size, size);

  const grad = ctx.createRadialGradient(
    size / 2,
    size / 2,
    size * 0.12,
    size / 2,
    size / 2,
    size * 0.5,
  );
  grad.addColorStop(0, "rgba(38, 34, 28, 0.34)");
  grad.addColorStop(0.55, "rgba(38, 34, 28, 0.16)");
  grad.addColorStop(1, "rgba(38, 34, 28, 0)");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, size, size);

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  return tex;
}

export function createFloorTextureSet(): FloorTextureSet {
  const wood = createWoodTexture();
  const tile = createCoolGreyTileTexture();
  const def = createLargeBeigeTileTexture();
  const contactGlow = createContactOcclusionTexture();
  return {
    wood,
    tile,
    default: def,
    contactGlow,
    dispose() {
      wood?.dispose();
      tile?.dispose();
      def?.dispose();
      contactGlow?.dispose();
    },
  };
}
