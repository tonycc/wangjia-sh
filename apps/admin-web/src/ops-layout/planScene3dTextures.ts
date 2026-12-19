import * as THREE from "three";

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

/**
 * 客餐厅 / 走廊：参考图同款 800×800 奶油柔光米白大砖（#ece6db，细浅暖灰砖缝）。
 */
function createLivingBeigeTileTexture(): THREE.CanvasTexture | null {
  const pair = createCanvas(512);
  if (!pair) return null;
  const [canvas, ctx] = pair;
  const size = 512;

  ctx.fillStyle = "#ece6db";
  ctx.fillRect(0, 0, size, size);

  const half = size / 2;
  const cellColors = ["#ede7dc", "#eae4d8", "#ece6db", "#eee8de"];
  for (let row = 0; row < 2; row += 1) {
    for (let col = 0; col < 2; col += 1) {
      const x = col * half;
      const y = row * half;
      ctx.fillStyle = cellColors[row * 2 + col];
      ctx.fillRect(x, y, half, half);

      const grad = ctx.createLinearGradient(x, y, x + half, y + half);
      grad.addColorStop(0, "rgba(255, 255, 255, 0.1)");
      grad.addColorStop(0.5, "rgba(195, 185, 168, 0.06)");
      grad.addColorStop(1, "rgba(255, 255, 255, 0.08)");
      ctx.fillStyle = grad;
      ctx.fillRect(x, y, half, half);
    }
  }

  ctx.strokeStyle = "#d9d2c5";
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

/**
 * 卫生间 / 浴室：参考图同款 600×600 暖水泥灰石纹砖（#c8c5be，与客餐厅形成清晰冷暖对比）。
 */
function createWetBathroomTileTexture(): THREE.CanvasTexture | null {
  const pair = createCanvas(512);
  if (!pair) return null;
  const [canvas, ctx] = pair;
  const size = 512;

  ctx.fillStyle = "#c8c5be";
  ctx.fillRect(0, 0, size, size);

  const half = size / 2;
  const shades = ["#cac7c0", "#c4c1ba", "#c7c4bd", "#ccc9c2"];
  for (let r = 0; r < 2; r += 1) {
    for (let c = 0; c < 2; c += 1) {
      const x = c * half;
      const y = r * half;
      ctx.fillStyle = shades[r * 2 + c];
      ctx.fillRect(x, y, half, half);

      const grad = ctx.createLinearGradient(x, y, x + half, y + half);
      grad.addColorStop(0, "rgba(255, 255, 255, 0.08)");
      grad.addColorStop(0.5, "rgba(120, 118, 112, 0.08)");
      grad.addColorStop(1, "rgba(255, 255, 255, 0.05)");
      ctx.fillStyle = grad;
      ctx.fillRect(x, y, half, half);
    }
  }

  ctx.strokeStyle = "#b0ada6";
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

  return configureSeamlessTexture(canvas, 1.2);
}

/**
 * 厨房 / 阳台：参考图同款 600×600 素雅浅米砖（#e5dfd4）。
 */
function createKitchenBalconyTileTexture(): THREE.CanvasTexture | null {
  const pair = createCanvas(512);
  if (!pair) return null;
  const [canvas, ctx] = pair;
  const size = 512;

  ctx.fillStyle = "#e5dfd4";
  ctx.fillRect(0, 0, size, size);

  const half = size / 2;
  const shades = ["#e7e1d6", "#e2dcd1", "#e5dfd4", "#e8e2d8"];
  for (let r = 0; r < 2; r += 1) {
    for (let c = 0; c < 2; c += 1) {
      ctx.fillStyle = shades[r * 2 + c];
      ctx.fillRect(c * half, r * half, half, half);
    }
  }

  ctx.strokeStyle = "#d2cbc0";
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

  return configureSeamlessTexture(canvas, 1.2);
}

/**
 * 浅亚麻编织地毯纹理（对标参考图客厅与卧室浅亚麻地毯）。
 */
function createRugWeaveTexture(): THREE.CanvasTexture | null {
  const pair = createCanvas(256);
  if (!pair) return null;
  const [canvas, ctx] = pair;
  const size = 256;

  ctx.fillStyle = "#d9ccb9";
  ctx.fillRect(0, 0, size, size);

  // 细密经纬亚麻编织感
  for (let y = 0; y < size; y += 4) {
    ctx.fillStyle = y % 8 === 0 ? "rgba(165, 146, 120, 0.22)" : "rgba(248, 242, 232, 0.2)";
    ctx.fillRect(0, y, size, 2);
  }
  for (let x = 0; x < size; x += 4) {
    ctx.fillStyle = x % 8 === 0 ? "rgba(155, 136, 110, 0.18)" : "rgba(248, 242, 232, 0.16)";
    ctx.fillRect(x, 0, 2, size);
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.repeat.set(6, 6);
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
