# RENDER-001 步骤 9：成本估算与许可证 / 部署审查

- 日期：2026-07-19
- 依据跑批：`apps/api/runs/render-001-step8-benchmark/`（步骤 8，248/248 PASS）
- 参考机器：Darwin 25.5.0 arm64，Python 3.14.4，cpu_count=10（开发机，非生产）
- 价格日期 / 地区：2026-07-19，以 **AWS ap-northeast-1（东京）按需** 公开标价为可复算参照；生产落地需按实际云厂商/合约重算

## 1. 实测资源输入（c=1 formal）

| 候选 | 最差夹具 warm P95 | 全夹具 warm P95 区间 | 成功率 |
|---|---:|---|---|
| blender | 6.93 s（bedroom-compact） | 5.07–6.93 s | 100% |
| three | 2.57 s（bedroom-compact） | 2.15–2.57 s | 100% |

并发证据（步骤 8）：c=2 与 c=4 各 5 轮正式样本均为 100% 成功；wave P50 约 6.1 s / 9.6 s（含并行墙钟）。

峰值 RSS / GPU 显存：本机 machine snapshot **未采集** → 记为 `unavailable`，不得记 0，也不得据此宣称通过「≤4 GiB」门槛。

## 2. 成本模型（可复算）

### 2.1 公式

```text
秒级占用 = warm_P95_seconds
小时占用 = 秒级占用 / 3600
单图算力成本 ≈ 小时占用 × 实例小时单价 / 有效并发利用率
月固定成本分摊（可选）= 闲置实例月费 / 月出图量
```

假设（显式，非开发机零边际）：

| 假设项 | 取值 | 说明 |
|---|---|---|
| 参照实例 A（GPU） | `g4dn.xlarge` ≈ **USD 0.526 / hour** | NVIDIA T4 16GB；适合 Blender EEVEE / Chromium WebGL |
| 参照实例 B（CPU） | `c6i.2xlarge` ≈ **USD 0.340 / hour** | 仅作 Three 软件渲染对照，非正式推荐 |
| 有效并发利用率 | Blender c=2 → 0.85；Three c=2 → 0.90 | 来自步骤 8 并发成功，非线性加速已打折 |
| 失败重试倍率 | 1.05 | 步骤 8 实测失败率 0，预留 5% 运维重试 |
| 闲置 | 按需启停，闲置系数 0 | 若常驻池需另加闲置费 |

### 2.2 单图估算（1024×1024，仅算力，不含带宽/存储/人工）

取各候选最差 warm P95：

| 候选 | P95 (s) | 实例 | 利用率 | 重试 | **USD / 图** |
|---|---:|---|---:|---:|---:|
| blender | 6.93 | g4dn.xlarge $0.526 | 0.85 | 1.05 | **≈ 0.00125** |
| three | 2.57 | g4dn.xlarge $0.526 | 0.90 | 1.05 | **≈ 0.00044** |
| three（CPU 对照） | 2.57 | c6i.2xlarge $0.340 | 0.70 | 1.05 | **≈ 0.00036** |

计算示例（blender）：

```text
(6.93 / 3600) × 0.526 / 0.85 × 1.05 ≈ 0.00125 USD
```

人民币粗换算（仅示意，汇率按 7.2）：blender ≈ ¥0.009 / 图；three ≈ ¥0.003 / 图。

**不得**把本机开发跑批的零云账单写成生产成本。存储（CAS/PNG/G-buffer）与出口带宽未计入；若长期保留 6 类 buffer，存储会显著高于单张 PNG。

## 3. 许可证与第三方组件清单

### 3.1 渲染运行时

| 组件 | 版本 | 许可证 | 工程结论 | 风险 / 条件 |
|---|---|---|---|---|
| Blender | 4.5.11 LTS | GPL-2.0-or-later | **可用（工程评估）** | 分发 Blender 二进制/修改需履行 GPL；渲染**图像产物**本身一般不因使用 Blender 而 GPL 化，但随镜像分发 Blender 时必须提供对应源码要约；升级需钉 LTS |
| Blender spike driver（本仓脚本） | spike 自有 | 随仓库 | 可用 | 勿把 GPL 二进制提交进 git |
| three.js | 0.185.1 | MIT | **可用** | 保留版权声明 |
| Playwright | 1.52.0 | Apache-2.0 | **可用** | 管理浏览器版本 |
| Chromium（Playwright build 1169） | 136.0.7103.25 | Chromium 复合许可 | **可用（容器需注意体积）** | 需随发行物提供第三方 notice；GPU/无头参数与驱动绑定；镜像体积大 |

本清单为**工程评估**，不替代法务意见。生产采用前需责任人确认 GPL 镜像分发与 Chromium notice 流程。

### 3.2 夹具资产（评测输入，非渲染器本体）

| 类别 | 许可 | 归因 |
|---|---|---|
| 家具 pack | CC-BY-4.0（见 `eval/renderer-fixtures/_asset-cache/furniture-notices.json`） | 需署名 |
| PBR 材质 | CC-BY-4.0（见 `eval/renderer-fixtures/_asset-cache/pbr-notices.json`） | 需署名 |
| 夹具 stub | `LICENSE_NOTICE.md` per fixture | 指向上述 notice |

生产环境不得静默替换为 `draft/unverified` 资产。

## 4. 部署与运维边界

| 维度 | Blender 候选 | Three 候选 |
|---|---|---|
| 运行形态 | headless 二进制 + Python driver；建议独立 worker 容器 | Node + pinned Chromium；建议独立 worker 容器 |
| GPU | EEVEE 强烈依赖 GPU；CPU 路径未作为正式候选 | WebGL2；本机 WebKit 软件栈可跑通，生产应绑 GPU |
| 镜像体积 | Blender LTS 数百 MB–GB 级 | Chromium + Node 亦大（数百 MB+） |
| 并发隔离 | 进程级（已验证 c=2/4） | 浏览器进程级（已验证 c=2/4） |
| 升级 | 钉 LTS，变更需重跑 RENDER 硬门槛 | 钉 three + Playwright Chromium revision |
| 可观测性 | manifest 时长字段 + JSONL | 同上；另需关注 context loss |
| 已知缺口 | 峰值 RSS `unavailable` | 同左；软件 WebGL 与生产 GPU 路径不等价 |

## 5. 步骤 9 状态（本文件覆盖范围）

| 项 | 状态 |
|---|---|
| 成本模型与可复算单价 | **已完成**（上文） |
| 许可证 / 部署审查 | **已完成**（工程评估） |
| 匿名化截图编号 | **已完成**（见盲评说明） |
| 双盲人工评分与仲裁 | **待评分员填写**（阻塞步骤 9 闭环） |

人工评分入口与密封揭盲说明见 [render-001-step9-blind-scoring.md](render-001-step9-blind-scoring.md)。
