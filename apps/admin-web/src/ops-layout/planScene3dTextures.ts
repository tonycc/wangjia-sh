import * as THREE from "three";

export interface FloorTextureSet {
  wood: THREE.CanvasTexture | null;
  tile: THREE.CanvasTexture | null;
  default: THREE.CanvasTexture | null;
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
  // ShapeGeometry UV 与顶点坐标一致（单位 m），设置 1 / tileWorldMeters 即真实物理尺寸平铺
  tex.repeat.set(1 / tileWorldMeters, 1 / tileWorldMeters);
  tex.needsUpdate = true;
  return tex;
}

function createWoodTexture(): THREE.CanvasTexture | null {
  const pair = createCanvas(512);
  if (!pair) return null;
  const [canvas, ctx] = pair;
  const size = 512;

  ctx.fillStyle = "#d8bd99";
  ctx.fillRect(0, 0, size, size);

  const plankCount = 8;
  const plankH = size / plankCount;
  const shades = ["#d8bd99", "#d2b48d", "#dec4a2", "#d5b892", "#dfc7a6", "#cfb18a", "#dabf9c", "#d3b68f"];

  for (let i = 0; i < plankCount; i += 1) {
    const y = i * plankH;
    ctx.fillStyle = shades[i % shades.length];
    ctx.fillRect(0, y, size, plankH);

    // 柔和木纹纤维线
    ctx.strokeStyle = "rgba(130, 96, 58, 0.09)";
    ctx.lineWidth = 1;
    for (let g = 0; g < 6; g += 1) {
      const gy = y + ((g + 0.5) / 6) * plankH;
      ctx.beginPath();
      ctx.moveTo(0, gy);
      ctx.bezierCurveTo(
        size * 0.33,
        gy + ((i + g) % 2 === 0 ? 2 : -2),
        size * 0.66,
        gy + ((i + g) % 2 === 0 ? -2 : 2),
        size,
        gy,
      );
      ctx.stroke();
    }

    // 错缝短接缝
    const jointX = ((i * 197 + 90) % (size - 80)) + 40;
    ctx.strokeStyle = "rgba(116, 86, 54, 0.24)";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(jointX, y);
    ctx.lineTo(jointX, y + plankH);
    ctx.stroke();

    // 长边板缝
    ctx.strokeStyle = "rgba(116, 86, 54, 0.26)";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(size, y);
    ctx.stroke();
  }

  return configureSeamlessTexture(canvas, 1.4);
}

function createLargeBeigeTileTexture(): THREE.CanvasTexture | null {
  const pair = createCanvas(512);
  if (!pair) return null;
  const [canvas, ctx] = pair;
  const size = 512;

  ctx.fillStyle = "#eee9e0";
  ctx.fillRect(0, 0, size, size);

  // 2x2 块 800mm 柔光米白大砖，带极细微的块间明度差与石材肌理
  const half = size / 2;
  const cellColors = ["#efeae1", "#ece6dc", "#ede8df", "#f0ebe3"];
  for (let row = 0; row < 2; row += 1) {
    for (let col = 0; col < 2; col += 1) {
      const x = col * half;
      const y = row * half;
      ctx.fillStyle = cellColors[row * 2 + col];
      ctx.fillRect(x, y, half, half);

      // 极淡大理石柔光纹理
      const grad = ctx.createLinearGradient(x, y, x + half, y + half);
      grad.addColorStop(0, "rgba(255, 255, 255, 0.14)");
      grad.addColorStop(0.5, "rgba(210, 200, 186, 0.06)");
      grad.addColorStop(1, "rgba(255, 255, 255, 0.1)");
      ctx.fillStyle = grad;
      ctx.fillRect(x, y, half, half);
    }
  }

  // 精致浅暖灰砖缝
  ctx.strokeStyle = "#dcd5ca";
  ctx.lineWidth = 2;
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

function createCoolGreyTileTexture(): THREE.CanvasTexture | null {
  const pair = createCanvas(512);
  if (!pair) return null;
  const [canvas, ctx] = pair;
  const size = 512;

  ctx.fillStyle = "#e2e1dc";
  ctx.fillRect(0, 0, size, size);

  const cells = 2;
  const step = size / cells;
  const shades = ["#e3e2dd", "#dfded8", "#e0dfda", "#e5e4df"];
  for (let r = 0; r < cells; r += 1) {
    for (let c = 0; c < cells; c += 1) {
      ctx.fillStyle = shades[r * cells + c];
      ctx.fillRect(c * step, r * step, step, step);
    }
  }

  ctx.strokeStyle = "#cbc9c2";
  ctx.lineWidth = 2;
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

export function createFloorTextureSet(): FloorTextureSet {
  const wood = createWoodTexture();
  const tile = createCoolGreyTileTexture();
  const def = createLargeBeigeTileTexture();
  return {
    wood,
    tile,
    default: def,
    dispose() {
      wood?.dispose();
      tile?.dispose();
      def?.dispose();
    },
  };
}
