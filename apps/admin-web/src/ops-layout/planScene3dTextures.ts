import * as THREE from "three";
import type { WallMaterial } from "@tonycc/plan-editor";

export interface FloorTextureSet {
  wood: THREE.CanvasTexture | null;
  wetTile: THREE.CanvasTexture | null;
  kitchenTile: THREE.CanvasTexture | null;
  default: THREE.CanvasTexture | null;
  rugWeave: THREE.CanvasTexture | null;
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
 * 卧室 / 书房：参考图同款温润浅橡木长条地板（#cfb28e ~ #c4a37d，细腻木纹 + 错缝细板缝）。
 */
function createWoodTexture(): THREE.CanvasTexture | null {
  const pair = createCanvas(512);
  if (!pair) return null;
  const [canvas, ctx] = pair;
  const size = 512;

  ctx.fillStyle = "#ccb08c";
  ctx.fillRect(0, 0, size, size);

  const plankCount = 12;
  const plankH = size / plankCount;
  const shades = [
    "#cfb390",
    "#c7a884",
    "#d2b794",
    "#c5a57f",
    "#cdb18d",
    "#c9ab87",
    "#d0b491",
    "#c3a37d",
    "#ceb18e",
    "#c8aa86",
    "#d1b592",
    "#c6a782",
  ];

  for (let i = 0; i < plankCount; i += 1) {
    const y = i * plankH;
    ctx.fillStyle = shades[i % shades.length];
    ctx.fillRect(0, y, size, plankH);

    // 细腻木纹纤维
    ctx.strokeStyle = "rgba(110, 80, 48, 0.12)";
    ctx.lineWidth = 1;
    for (let g = 0; g < 5; g += 1) {
      const gy = y + ((g + 0.5) / 5) * plankH;
      ctx.beginPath();
      ctx.moveTo(0, gy);
      ctx.bezierCurveTo(
        size * 0.32,
        gy + ((i + g) % 2 === 0 ? 1.4 : -1.4),
        size * 0.68,
        gy + ((i + g) % 2 === 0 ? -1.4 : 1.4),
        size,
        gy,
      );
      ctx.stroke();
    }

    // 错缝短接缝
    const jointX = ((i * 173 + 82) % (size - 80)) + 40;
    ctx.strokeStyle = "rgba(110, 82, 52, 0.28)";
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(jointX, y);
    ctx.lineTo(jointX, y + plankH);
    ctx.stroke();

    // 长边板缝
    ctx.strokeStyle = "rgba(110, 82, 52, 0.28)";
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(size, y);
    ctx.stroke();
  }

  return configureSeamlessTexture(canvas, 1.8);
}

function drawSeamlessTileGrid(
  ctx: CanvasRenderingContext2D,
  size: number,
  groutColor: string,
  groutWidth: number,
) {
  const half = size / 2;
  const edgeW = groutWidth / 2;
  ctx.fillStyle = groutColor;
  // 边缘各画一半宽度，RepeatWrapping 拼接后正好形成完整等宽砖缝
  ctx.fillRect(0, 0, size, edgeW);
  ctx.fillRect(0, size - edgeW, size, edgeW);
  ctx.fillRect(0, 0, edgeW, size);
  ctx.fillRect(size - edgeW, 0, edgeW, size);
  // 中心十字完整砖缝
  ctx.fillRect(0, half - edgeW, size, groutWidth);
  ctx.fillRect(half - edgeW, 0, groutWidth, size);

  // 砖面极淡内倒角亮边，增强单块瓷砖的立体平铺层次
  ctx.strokeStyle = "rgba(255, 252, 245, 0.32)";
  ctx.lineWidth = 1.5;
  for (let r = 0; r < 2; r += 1) {
    for (let c = 0; c < 2; c += 1) {
      const x = c * half + edgeW + 1;
      const y = r * half + edgeW + 1;
      const span = half - groutWidth - 2;
      ctx.strokeRect(x, y, span, span);
    }
  }
}

/**
 * 客餐厅 / 走廊：参考图同款 800×800 奶油暖米大砖（#e2d7c5，柔光微纹 + 清晰浅暖灰砖缝）。
 */
function createLivingBeigeTileTexture(): THREE.CanvasTexture | null {
  const pair = createCanvas(512);
  if (!pair) return null;
  const [canvas, ctx] = pair;
  const size = 512;

  ctx.fillStyle = "#e2d7c5";
  ctx.fillRect(0, 0, size, size);

  const half = size / 2;
  const cellColors = ["#e4d9c7", "#ded2bf", "#e2d7c5", "#e6dccb"];
  for (let row = 0; row < 2; row += 1) {
    for (let col = 0; col < 2; col += 1) {
      const x = col * half;
      const y = row * half;
      ctx.fillStyle = cellColors[row * 2 + col];
      ctx.fillRect(x, y, half, half);

      // 柔和的暖石材云纹与微明暗过渡（避免过白高光洗色）
      const grad = ctx.createLinearGradient(x, y, x + half, y + half);
      grad.addColorStop(0, "rgba(255, 250, 240, 0.08)");
      grad.addColorStop(0.5, "rgba(176, 160, 136, 0.09)");
      grad.addColorStop(1, "rgba(255, 248, 236, 0.05)");
      ctx.fillStyle = grad;
      ctx.fillRect(x, y, half, half);

      // 细腻浅石纹斜脉
      ctx.strokeStyle = "rgba(175, 160, 138, 0.14)";
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      ctx.moveTo(x + 24 + ((row * 37 + col * 53) % 40), y + 18);
      ctx.quadraticCurveTo(
        x + half * 0.52,
        y + half * (row === col ? 0.42 : 0.62),
        x + half - 20,
        y + half - 26,
      );
      ctx.stroke();
    }
  }

  drawSeamlessTileGrid(ctx, size, "#beb19b", 5);

  return configureSeamlessTexture(canvas, 1.6);
}

/**
 * 卫生间 / 浴室：参考图同款 600×600 暖水泥灰石纹砖（#beb9b0，与客餐厅形成清晰冷暖对比）。
 */
function createWetBathroomTileTexture(): THREE.CanvasTexture | null {
  const pair = createCanvas(512);
  if (!pair) return null;
  const [canvas, ctx] = pair;
  const size = 512;

  ctx.fillStyle = "#beb9b0";
  ctx.fillRect(0, 0, size, size);

  const half = size / 2;
  const shades = ["#c1bcb3", "#b8b3aa", "#beb9b0", "#c3beb5"];
  for (let r = 0; r < 2; r += 1) {
    for (let c = 0; c < 2; c += 1) {
      const x = c * half;
      const y = r * half;
      ctx.fillStyle = shades[r * 2 + c];
      ctx.fillRect(x, y, half, half);

      const grad = ctx.createLinearGradient(x, y, x + half, y + half);
      grad.addColorStop(0, "rgba(255, 255, 255, 0.06)");
      grad.addColorStop(0.5, "rgba(105, 102, 96, 0.11)");
      grad.addColorStop(1, "rgba(255, 255, 255, 0.04)");
      ctx.fillStyle = grad;
      ctx.fillRect(x, y, half, half);
    }
  }

  drawSeamlessTileGrid(ctx, size, "#969188", 5);

  return configureSeamlessTexture(canvas, 1.2);
}

/**
 * 厨房 / 阳台：参考图同款 600×600 素雅浅米砖（#dad0be）。
 */
function createKitchenBalconyTileTexture(): THREE.CanvasTexture | null {
  const pair = createCanvas(512);
  if (!pair) return null;
  const [canvas, ctx] = pair;
  const size = 512;

  ctx.fillStyle = "#dad0be";
  ctx.fillRect(0, 0, size, size);

  const half = size / 2;
  const shades = ["#ddd3c2", "#d5cbb9", "#dad0be", "#dfd5c4"];
  for (let r = 0; r < 2; r += 1) {
    for (let c = 0; c < 2; c += 1) {
      const x = c * half;
      const y = r * half;
      ctx.fillStyle = shades[r * 2 + c];
      ctx.fillRect(x, y, half, half);

      const grad = ctx.createLinearGradient(x, y, x + half, y + half);
      grad.addColorStop(0, "rgba(255, 252, 244, 0.06)");
      grad.addColorStop(0.5, "rgba(168, 155, 134, 0.08)");
      grad.addColorStop(1, "rgba(255, 252, 244, 0.04)");
      ctx.fillStyle = grad;
      ctx.fillRect(x, y, half, half);
    }
  }

  drawSeamlessTileGrid(ctx, size, "#b5aa95", 5);

  return configureSeamlessTexture(canvas, 1.2);
}

/**
 * 暖亚麻/黄麻粗颗粒编织地毯纹理（对标参考图客厅与卧室编织地毯，与暖米地砖拉开清晰色差与肌理层次）。
 */
function createRugWeaveTexture(): THREE.CanvasTexture | null {
  const pair = createCanvas(512);
  if (!pair) return null;
  const [canvas, ctx] = pair;
  const size = 512;

  // 暖亚麻基色，与 #e2d7c5 客厅地砖形成明显但协调的层次差
  ctx.fillStyle = "#bda789";
  ctx.fillRect(0, 0, size, size);

  // 粗颗粒交叉经纬麻绳编织格（16px 单元，鸟瞰缩小时依然清晰保留编织肌理）
  const cell = 16;
  const cols = size / cell;
  const rows = size / cell;
  for (let r = 0; r < rows; r += 1) {
    for (let c = 0; c < cols; c += 1) {
      const x = c * cell;
      const y = r * cell;
      const isWarp = (r + c) % 2 === 0;
      const seed = (r * 31 + c * 17) % 11;
      const toneShift = (seed - 5) * 2;

      if (isWarp) {
        // 纵向麻绳段
        ctx.fillStyle = `rgb(${198 + toneShift}, ${178 + toneShift}, ${149 + toneShift})`;
        ctx.fillRect(x + 1, y + 1, cell - 2, cell - 2);
        ctx.fillStyle = "rgba(122, 99, 71, 0.34)";
        ctx.fillRect(x + 1, y + cell - 3, cell - 2, 2);
        ctx.fillStyle = "rgba(245, 236, 220, 0.28)";
        ctx.fillRect(x + 2, y + 1, cell - 4, 2);
      } else {
        // 横向麻绳段
        ctx.fillStyle = `rgb(${176 + toneShift}, ${155 + toneShift}, ${126 + toneShift})`;
        ctx.fillRect(x + 1, y + 1, cell - 2, cell - 2);
        ctx.fillStyle = "rgba(110, 88, 62, 0.36)";
        ctx.fillRect(x + cell - 3, y + 1, 2, cell - 2);
        ctx.fillStyle = "rgba(236, 224, 204, 0.22)";
        ctx.fillRect(x + 1, y + 2, 2, cell - 4);
      }
    }
  }

  // 编织缝隙微暗网格
  ctx.strokeStyle = "rgba(112, 92, 68, 0.24)";
  ctx.lineWidth = 1.2;
  for (let i = 0; i <= size; i += cell) {
    ctx.beginPath();
    ctx.moveTo(0, i);
    ctx.lineTo(size, i);
    ctx.moveTo(i, 0);
    ctx.lineTo(i, size);
    ctx.stroke();
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  tex.repeat.set(3, 3);
  tex.needsUpdate = true;
  return tex;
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
  const wetTile = createWetBathroomTileTexture();
  const kitchenTile = createKitchenBalconyTileTexture();
  const def = createLivingBeigeTileTexture();
  const rugWeave = createRugWeaveTexture();
  const contactGlow = createContactOcclusionTexture();
  return {
    wood,
    wetTile,
    kitchenTile,
    default: def,
    rugWeave,
    contactGlow,
    dispose() {
      wood?.dispose();
      wetTile?.dispose();
      kitchenTile?.dispose();
      def?.dispose();
      rugWeave?.dispose();
      contactGlow?.dispose();
    },
  };
}

const WALL_TEXTURE_SIZE = 256;

/** 墙面纹理的明暗，与小程序一致；周期须整除纹理尺寸，接缝处才连续。 */
function wallShade(id: string, x: number, y: number): number {
  const wave = (value: number, cycles: number) => Math.sin((value / WALL_TEXTURE_SIZE) * 2 * Math.PI * cycles);
  if (id.startsWith("wall-tile")) return x < 3 || y < 2 ? 200 : 253;
  // 一个单元 600mm 宽，竖向分为 4 块板，木纹沿高度方向。
  if (id.startsWith("wall-wood")) {
    return x % 64 < 1 ? 190 : 244 + 6 * wave(x + 2 * wave(y, 1), 13) + 4 * wave(x, 37);
  }
  return 246 + 5 * wave(x, 16) + 3 * wave(y, 32) * wave(x, 8);
}

/** 墙面材质的纹理，已含材质颜色；纯色材质返回 null。 */
export function createWallTexture({ id, color, texture }: WallMaterial): THREE.CanvasTexture | null {
  const pair = texture ? createCanvas(WALL_TEXTURE_SIZE) : null;
  if (!texture || !pair) return null;
  const [canvas, ctx] = pair;
  const rgb = [1, 3, 5].map((start) => Number.parseInt(color.slice(start, start + 2), 16));
  const image = ctx.createImageData(WALL_TEXTURE_SIZE, WALL_TEXTURE_SIZE);
  for (let y = 0; y < WALL_TEXTURE_SIZE; y += 1) {
    for (let x = 0; x < WALL_TEXTURE_SIZE; x += 1) {
      const shade = wallShade(id, x, y) / 255;
      image.data.set([...rgb.map((channel) => channel * shade), 255], (y * WALL_TEXTURE_SIZE + x) * 4);
    }
  }
  ctx.putImageData(image, 0, 0);
  const tex = configureSeamlessTexture(canvas, 1);
  tex.repeat.set(1000 / texture.width, 1000 / texture.height);
  return tex;
}
