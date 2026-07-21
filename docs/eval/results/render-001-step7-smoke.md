# RENDER-001 步骤 7：双候选 preflight / 单夹具 smoke

- 日期：2026-07-19（硬门槛复测通过）
- 夹具：`living-rect-openings`（1024×1024）
- 候选：`blender`（4.5.11 LTS EEVEE Next）、`three`（three@0.185.1 + Chromium 136 / Playwright 1.52.0 build 1169）
- 原始产物：`apps/api/runs/render-001-step7-smoke/`（gitignore）
- 命令：

```sh
cd apps/api
export RENDER_SPIKE_BLENDER_BIN="$PWD/.tools/blender/4.5.11/Blender.app/Contents/MacOS/Blender"
uv run python scripts/run_renderer_spike.py preflight \
  --fixtures eval/renderer-fixtures --candidates blender,three
uv run python scripts/run_renderer_spike.py smoke \
  --fixtures eval/renderer-fixtures --candidates blender,three \
  --offline --fixture living-rect-openings --timeout-s 300 \
  --out runs/render-001-step7-smoke
```

## 结论

| 检查项 | blender | three |
|---|---|---|
| Preflight（版本/能力/WebGL2） | PASS | PASS |
| 六类输出 + manifest 写出 | PASS | PASS |
| 断网护栏下完成（loopback 放行） | PASS | PASS |
| 残留进程清理 | PASS | PASS |
| 结构硬门槛（ID/采样/开口/depth/normal） | **PASS** | **PASS** |
| 允许进入步骤 8 正式跑批 | **是** | **是** |

步骤 7 结构硬门槛已在同一夹具上对两候选同时变绿，**可以进入步骤 8**。

## 硬门槛复测中修复的根因

1. **Blender Y-up**：glTF 导入默认转 Z-up，而 spike 相机/契约为 Y-up → 在导入根上加 `-90° X` 校正。
2. **评测投影用手系**：evaluator 改用与 Three/Blender 一致的右手相机基（`forward×up`），不再复用 AI 控制图的左手 `perspective.camera_basis`。
3. **夹具相机**：`living-rect-openings` 覆盖 SE 角 + 86° FOV，使门/窗进入画幅；expected 仅冻结视锥内可见 ID/采样/开口（开口 bbox 裁到画幅，遮挡下要求 got ⊆ expected）。
4. **Three 节点名**：GLTFLoader 会去掉 `:`，匹配时做规范化；ID 用 Float RT 写 `uCode`；缺法线时 `computeVertexNormals()`；G-buffer 用 `DoubleSide`；法线经 `MeshNormalMaterial` + byte RT 再变回世界空间。
5. **深度**：两候选统一为相机前向深度（非射线欧氏距离）；墙体采样容差 10 mm（代理体厚度）。

## 下一步

步骤 8：同一参考机器、断网、冻结配置下，每候选×每夹具 1 次预热 + ≥20 次正式重复，以及并发 2/4 各 5 轮。
