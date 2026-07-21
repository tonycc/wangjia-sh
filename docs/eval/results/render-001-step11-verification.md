# RENDER-001 步骤 11 验证记录

日期：2026-07-19
工作区：`.worktrees/scene-001`
文档定位：2026-07-19 步骤 11 及 2026-07-20 审查修复历史验证记录。
该轮次结论：原步骤 11 **PASS**；2026-07-20 审查修复与机械复验已通过，修复版 PBR 盲评已揭盲但双候选未过人工 hard gate，RENDER-001 当时结论为 **EXTEND**，RENDER-002 当时继续阻塞。
当前状态（2026-07-21 文档同步）：最终家具权威盲评与 fresh 基准已将 RENDER-001 更新为 `GO`；Blender 为唯一首选；RENDER-002 已解除阻塞，任务级计划待确认。见[渲染器选型决策报告](render-001-renderer-decision.md)与[家具权威盲评揭盲汇总](render-001-furniture-authority-blind-scores.md)。

## 0. 2026-07-20 审查修复复验

本节覆盖代码审查后补修的问题；它修正并补充 2026-07-19 的步骤 11 记录，不删除历史证据。

| 检查项 | 命令 / 动作 | 结果 |
|--------|-------------|------|
| Python 渲染 spike 单测 | `uv run pytest -q tests/scripts/renderer_spike` | 审查首轮 **65 passed, 3 skipped**；机械复验后 **68 passed** |
| Python 扩大回归 | `uv run pytest -q tests/scripts/renderer_spike tests/domains/scene_compiler tests/domains/scenes` | 审查首轮 **145 passed, 3 skipped**；机械复验后 **148 passed** |
| Ruff | `uv run ruff check scripts/renderer_spike scripts/run_renderer_spike.py scripts/build_renderer_fixtures.py tests/scripts/renderer_spike` | **PASS** |
| Three test | `npm --workspace packages/renderer-spike-three run test` | **PASS**（1 test） |
| Three typecheck | `npm --workspace packages/renderer-spike-three run typecheck` | **PASS** |
| fixture package 重建 | `uv run python scripts/build_renderer_fixtures.py` | **PASS**；package 写入 dirty/untracked 指纹 |
| Three preflight | `npm --workspace packages/renderer-spike-three run preflight`；`uv run python scripts/run_renderer_spike.py preflight --fixtures eval/renderer-fixtures --candidates three` | **PASS**；Chromium 136.0.7103.25 / Playwright build 1169 / WebGL2 ok |
| Three 四夹具 smoke | `uv run python scripts/run_renderer_spike.py smoke --fixtures eval/renderer-fixtures --candidates three --offline --out runs/render-001-remediation-three-smoke-all-2 --timeout-s 300 --keep-work` | **4/4 PASS**，`residual_ok=true` |
| Blender 四夹具 smoke | `uv run python scripts/run_renderer_spike.py smoke --fixtures eval/renderer-fixtures --candidates blender --offline --out runs/render-001-remediation-blender-smoke-all-7 --timeout-s 300 --keep-work` | **4/4 PASS**，`residual_ok=true` |
| Full benchmark | `uv run python scripts/run_renderer_spike.py benchmark --fixtures eval/renderer-fixtures --candidates blender,three --concurrency 1,2,4 --offline --out runs/render-001-remediation-full-benchmark-1 --timeout-s 300` | **248/248 ok**；formal **240/240 ok**；`repeatability_ok=true`；`missing_peak_rss_run_ids=[]`；`residual_ok=true` |
| Analyze CLI | `uv run python scripts/run_renderer_spike.py analyze --run runs/render-001-remediation-full-benchmark-1 --scores runs/render-001-step9-blind/scores-pbr.csv --out ../../docs/eval/results/render-001-remediation-full-benchmark-analysis.md` | **PASS**；`mechanical_ok=true`，`decision_hint=MECHANICAL_PASS_REVIEW_REQUIRED` |
| 修复版盲评包 | `uv run python scripts/export_blind_pbr_gallery.py --run runs/render-001-remediation-full-benchmark-1 --out runs/render-001-remediation-blind --seed 20260720` | **8 panels**；`scores-template.csv` 已生成；候选身份在 `reveal-key.json` 中密封 |
| 修复版 PBR 盲评揭盲 | 评分文件：`runs/render-001-remediation-blind/scores-template.csv`；揭盲：`runs/render-001-remediation-blind/reveal-key.json`；汇总见 [修复版盲评评分汇总](./render-001-remediation-blind-scores.md) | Blender 总分 **3.75**、结构观感 **2.00**，未过结构硬门槛；Three 总分 **1.40**，未过；最大评分员分差 **0**，无需仲裁；最终 **EXTEND** |
| Whitespace | `git diff --check` | **PASS** |

审查修复覆盖：

- RSS 采样、缺失判失败和 summary 输出；
- 20× 重复性 hard gate（semantic/instance/protect exact hash、PBR SSIM、depth/normal 最大差异）；
- Blender PBR 与 G-buffer 使用同一几何；
- Three staging render LOD 与完整 PBR maps；
- depth 5mm、开口遮挡感知 evaluator；
- PBR 许可证晋升显式证据校验；
- fixture package 对 dirty/untracked 源码写入可追踪指纹；
- 子进程离线标记与 Blender/Chromium/page 层离线拦截；
- `run_renderer_spike.py analyze` 由空实现改为读取 summary/metrics/score 并写报告；
- 移除 RENDER-001 对 production `furniture_layout.py` 的范围污染。

机械复验摘要：

- warm P95：Blender 10.77–19.16s；Three 2.50–3.00s，均低于 30s 门槛。
- RSS P95：Blender 约 746–823MB；Three 约 288–292MB，均低于 4 GiB 门槛。
- 重复性：8 组候选×夹具全部 `ok=true`；semantic / instance / protect exact hash 全部稳定；PBR SSIM ≥0.9999999997；depth/normal 最大差异 0。

该轮次当时限制（历史）：

- 当时机械 hard gate 已补齐；PBR 人工盲评已完成，但双候选未通过人工 hard gate。
- 当时继续推进前需要用户/架构确认：是否再做一轮只聚焦 Blender 结构观感的 EXTEND，或调整候选/目标策略。
- 当时工作区仍有 COMPILER/admin/wechat/api-client 等既有改动，须与 RENDER-001 改动分开识别。

## 1. 原步骤 11 命令与结果（2026-07-19 历史记录）

| 检查项 | 命令 / 动作 | 结果 |
|--------|-------------|------|
| Python 测试 | `uv run pytest -q tests/scripts/renderer_spike tests/domains/scene_compiler tests/domains/scenes` | **122 passed**（约 9.9s） |
| Ruff | `uv run ruff check scripts/renderer_spike scripts/run_renderer_spike.py scripts/export_blind_pbr_gallery.py tests/scripts/renderer_spike` | **All checks passed** |
| Three test | `npm --workspace packages/renderer-spike-three run test` | **1 passed**（pinned versions） |
| Three typecheck | `npm --workspace packages/renderer-spike-three run typecheck` | **PASS**（`tsc --noEmit`） |
| Three lint | `npm --workspace packages/renderer-spike-three run lint` | **N/A** — package 未定义 `lint` script（非失败） |
| Preflight | `run_renderer_spike.py preflight --candidates blender,three --offline` | 历史结果：双候选 **ok=true**（Blender 4.5.11 EEVEE；Chromium 136 + three 0.185.1）；2026-07-20 当前机器缺 Chromium，需重跑 |
| 干净 smoke | 删除后重建 `runs/render-001-step11-verify`；`--offline` 双候选×4 夹具 | **8/8 ok+eval_ok**；`residual_ok=true` |
| Full benchmark | 计划列出的 20×重复 / 并发 2/4 | **未重跑**；复用步骤 8 证据（248/248 PASS，见 [render-001-step8-benchmark.md](./render-001-step8-benchmark.md)） |
| Analyze CLI | `run_renderer_spike.py analyze` | 决策报告已由步骤 10 手写落盘（[render-001-renderer-decision.md](./render-001-renderer-decision.md)）；未强制重跑 stub analyze |
| timeout/cancel | pytest `test_runner_timeout_*` / `test_runner_cancel_*` / adapter 契约测试 | 含于上述 122 passed |
| `git diff --check` | 工作区 | **PASS**（无 whitespace 报错） |

环境：`RENDER_SPIKE_BLENDER_BIN=apps/api/.tools/blender/4.5.11/.../Blender`（仅环境变量，未写入 `.env`）。

## 2. 原步骤 11 范围漂移（2026-07-19 历史记录）

### 2.1 RENDER-001 自有变更（允许）

约 55 条路径，集中在：

- `apps/api/scripts/renderer_spike/`、`run_renderer_spike.py`、`export_blind_pbr_gallery.py`、`build_renderer_fixtures.py`、`install_blender_lts.sh`
- `apps/api/tests/scripts/renderer_spike/`
- `apps/api/eval/renderer-fixtures/`（大文件 cache/artifacts 已 gitignore）
- `packages/renderer-spike-three/`
- `docs/eval/results/render-001-*.md`
- 任务级计划与根 `.gitignore` 中对 `runs/`、`.tools/`、fixture cache、spike browser 的忽略规则

**未出现** RENDER-001 对以下路径的新增改动：`domains/rendering/`、production worker、OpenAPI/generated client、管理端、微信小程序。

### 2.2 同工作区其它改动（非本任务，须分开识别）

工作区仍含 COMPILER-001 / 资产 / 管理端 / 小程序 / api-client 等既有改动（如 `scene_compiler/`、`design_assets/`、`admin-web/`、`wechat-miniapp/`、`packages/api-client/`）。
步骤 11 **不将其计为 RENDER-001 范围漂移**；也未覆盖或回滚这些文件。

### 2.3 产物与凭据

- `apps/api/runs/**`、`.tools/blender/**`、fixture `_asset-cache` / `assets` / `artifacts` 均被 ignore，**未进入** `git status` 待提交列表。
- 未发现 Blender/Chromium 二进制或真实凭据被跟踪。

## 3. 与决策的关系

- 机械 hard gate 结论为 **PASS**，但人工 PBR hard gate 结论为 **FAIL**。
- 本文件对应的 2026-07-20 审查修复、机械复验、修复版 PBR 盲评与当轮评审后，RENDER-001 当时最终为 **EXTEND**。
- 在该轮证据下，**RENDER-002 当时仍保持阻塞**；不得基于本轮结果进入生产链路改造。后续该结论已被家具权威重设计、fresh 完整基准与最终双盲取代，当前 RENDER-001 为 `GO`，RENDER-002 已解除阻塞且任务级计划待确认。
