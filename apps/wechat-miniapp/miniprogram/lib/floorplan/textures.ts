// 程序化生成的简模贴图(spike 阶段自给自足:不依赖外部图片/COS/域名白名单)。
// 绘制逻辑保持纯函数(只吃 2D 上下文),小程序端用 wx 离屏 canvas、验证 harness 用浏览器
// canvas 各自喂进来,保证"预览所见=真机所绘"。二期换真实照片贴图(走 COS)时替换即可。

// 只声明用到的 2D 上下文能力,避免依赖 DOM lib(小程序 tsconfig 未含 DOM)。
// 小程序离屏 canvas 2D context 与浏览器 CanvasRenderingContext2D 均满足该结构。
export interface Canvas2DContext {
  fillStyle: string;
  globalAlpha: number;
  lineWidth: number;
  strokeStyle: string;
  beginPath(): void;
  fillRect(x: number, y: number, width: number, height: number): void;
  lineTo(x: number, y: number): void;
  moveTo(x: number, y: number): void;
  stroke(): void;
}

const PLANK_ROWS = 5;
const PLANK_SHADES = ["#b98d5b", "#ac7f4f", "#c29a6b", "#a07747", "#b58a58"];
const GROOVE = "#5c4325";
const GRAIN = "#6d5233";

// 在方形贴图上画横向木地板:分板 → 每板基色 + 波状木纹 + 板缝凹槽 + 交错短缝 + 细噪点。
// 需与真实照片贴图区分:这是"体量+材质方向可读"的简模木纹,不追求纹理照片级。
export function paintWoodFloor(ctx: Canvas2DContext, size: number): void {
  const plankHeight = size / PLANK_ROWS;

  // 底色打底(板缝处露出的暗色),避免板间缝隙透出画布默认色
  ctx.fillStyle = "#8f6c42";
  ctx.fillRect(0, 0, size, size);

  for (let row = 0; row < PLANK_ROWS; row += 1) {
    const y = row * plankHeight;
    ctx.fillStyle = PLANK_SHADES[row % PLANK_SHADES.length];
    ctx.fillRect(0, y, size, plankHeight);

    // 木纹:每板数条波状细线,叠加半透明
    ctx.globalAlpha = 0.14;
    ctx.strokeStyle = GRAIN;
    ctx.lineWidth = 1;
    for (let g = 0; g < 7; g += 1) {
      const grainY = y + (plankHeight * (g + 0.5)) / 7;
      ctx.beginPath();
      ctx.moveTo(0, grainY);
      for (let x = 0; x <= size; x += 16) {
        ctx.lineTo(x, grainY + Math.sin((x / size) * Math.PI * 2 + row + g) * 1.2);
      }
      ctx.stroke();
    }
    ctx.globalAlpha = 1;

    // 板缝凹槽(板下边)
    ctx.fillStyle = GROOVE;
    ctx.fillRect(0, y + plankHeight - 1.5, size, 1.5);

    // 交错短缝:相邻板错位,避免通缝
    const seamX = row % 2 === 0 ? size * 0.5 : size * 0.28;
    ctx.fillRect(seamX, y, 1.5, plankHeight);
  }

  // 细噪点:打散平板感
  ctx.globalAlpha = 0.05;
  ctx.fillStyle = "#3d2c17";
  for (let n = 0; n < 450; n += 1) {
    ctx.fillRect(Math.random() * size, Math.random() * size, 1, 1);
  }
  ctx.globalAlpha = 1;
}
