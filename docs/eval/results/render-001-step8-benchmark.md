# RENDER-001 步骤 8：正式重复与并发跑批

- 日期：2026-07-19
- 候选：`blender`（4.5.11 LTS EEVEE Next）、`three`（three@0.185.1 + Chromium 136 / Playwright 1.52.0 build 1169）
- 夹具：4 个冻结包（`living-rect-openings` / `living-l-shape` / `bedroom-rect-pbr` / `bedroom-compact-multi-opening`），1024×1024
- 原始产物：`apps/api/runs/render-001-step8-benchmark/`（gitignore）
- 参考机器：Darwin 25.5.0 arm64，Python 3.14.4，cpu_count=10，hostname_hash=`7673eb0ddac0157d`
- schedule seed：`20260719`

## 命令

```sh
cd apps/api
export RENDER_SPIKE_BLENDER_BIN="$PWD/.tools/blender/4.5.11/Blender.app/Contents/MacOS/Blender"
uv run python scripts/run_renderer_spike.py benchmark \
  --fixtures eval/renderer-fixtures \
  --candidates blender,three \
  --offline --warmups 1 --repeats 20 \
  --concurrency 1,2,4 --concurrent-rounds 5 \
  --timeout-s 300 \
  --out runs/render-001-step8-benchmark
```

## 结论

| 检查项 | 结果 |
|---|---|
| 调度规模 | 248 次（c=1: 8×(1+20)=168；c=2: 40；c=4: 40） |
| 成功率 | **248/248 PASS**（含硬门槛 eval） |
| 残留进程 | `residual_ok=true` |
| 断网护栏 | 全程 `--offline` |
| 并发 2 | **40/40 PASS**，20 个真实并行 wave |
| 并发 4 | **40/40 PASS**，10 个真实并行 wave |
| warm P95 ≤ 30s（c=1 formal） | **PASS**（Blender 最差 ~6.9s；Three 最差 ~2.6s） |
| 允许进入步骤 9 | **是** |

## c=1 formal 时长（仅正式重复，不含预热/并发）

| 候选 | 夹具 | n | P50 (ms) | P95 (ms) | 成功 |
|---|---|---:|---:|---:|---|
| blender | living-rect-openings | 20 | 4950 | 5074 | 20/20 |
| blender | living-l-shape | 20 | 5256 | 5438 | 20/20 |
| blender | bedroom-rect-pbr | 20 | 5224 | 5566 | 20/20 |
| blender | bedroom-compact-multi-opening | 20 | 5695 | 6929 | 20/20 |
| three | living-rect-openings | 20 | 1963 | 2213 | 20/20 |
| three | living-l-shape | 20 | 1856 | 2147 | 20/20 |
| three | bedroom-rect-pbr | 20 | 2048 | 2226 | 20/20 |
| three | bedroom-compact-multi-opening | 20 | 2183 | 2573 | 20/20 |

说明：`summary.json` 中的分位数把 c=2/4 正式轮次混入同一桶（每键 count=30），并发争用会抬高 P95；上表只统计 concurrency=1 的 formal 样本，符合步骤 8 的 warm 分位数口径。

## 并发证据

| 并发 | 运行数 | 成功 | waves | wave 全成功 | wave duration P50 |
|---|---:|---:|---:|---|---:|
| 2 | 40 | 40 | 20 | 20/20 | 6101 ms |
| 4 | 40 | 40 | 10 | 10/10 | 9603 ms |

Runner 已实现真实线程池并行（同 concurrency 的 schedule 槽按 wave 同时执行），offline socket 护栏在进程级外层持有，避免多线程重复 monkeypatch。

## 进入步骤 8 前补齐的硬门槛修复（摘要）

四夹具双候选 smoke 全绿后才开跑。主要改动：

1. 重建夹具相机与可见 expected（L 形/卧室/紧凑卧室）
2. 地板采样避开家具 footprint；紧凑卧室改用显式西墙采样（避开门洞）
3. Three 法线改为屏幕导数面法线；开口 bbox 分析投影加 pad
4. depth 容差 25 mm（代理墙体厚度）
5. runner：`concurrent_rounds` + 真实并发 wave

## 未覆盖 / 留给后续步骤

- 峰值 RSS / GPU 显存在本机 machine snapshot 中标记为未采集（步骤 8 不阻塞；步骤 9 成本与部署分析需补）
- 确定性逐字节 hash / SSIM 重复性、PBR 双盲评分、许可证清单：步骤 9–10
- 选型结论 `GO/EXTEND/NO_GO`：步骤 10–12

## 下一步

步骤 9：盲评 PBR 下限、成本估算、许可证与部署边界。
