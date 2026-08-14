# ASSET-MODEL-003 FBX 自动派生实施计划

状态: 进行中（2026-08-14；代码闭环已完成，待多类固定样本与真实腾讯云验收）

对应规格:

- [设计模型自动派生优化设计](../specs/2026-08-14-design-model-derivation-optimization-design.md)

前置任务:

- [ASSET-MODEL-001 派生产物配置契约](./2026-08-14-task-ASSET-MODEL-001-artifact-profile-contract-implementation-plan.md)（已完成）
- [ASSET-MODEL-002 FBX 源文件直传与加工任务](./2026-08-14-task-ASSET-MODEL-002-fbx-source-ingestion-implementation-plan.md)（已完成）

## 1. 任务目标

完成设计模型自动派生优化的 M2：由独立 `model-derivation` Celery Worker 消费 M1 创建的
`queued` 任务，将不可变 FBX/ZIP 源对象下载到单任务临时目录，完成静态网格解析、米制/Y-up/
`+Z` 正面轴标准化，并真实生成、校验和上传以下派生产物：

- `canonical.glb`
- `plan_2d.webp`
- `preview_lod1.glb`
- `preview_lod2.glb`
- `ai_control.glb`
- `appearance_ref` WebP（最多 4 个视角）

所有产物必须满足 M0 Artifact Profile；正常流程不生成 `preview_lod0`，也不恢复旧 `render`
模型。任务成功后保存不可变 Artifact、ValidationReport 和版本化 manifest；失败必须进入可诊断
终态并可安全重试，任务结束后不得保留本地源文件或转换结果。生产退出条件同时包含：该链路
能以无 GPU、单并发方式部署到当前腾讯云轻量应用服务器，并可在资源不足时不改业务契约地
迁移到同地域独立 CVM Worker。

## 2. 涉及文件或模块

- `apps/api/app/domains/design_assets/derivation.py`：任务状态机、临时工作区、转换器协议、
  产物门禁、上传和数据库提交。
- `apps/api/app/workers/design_asset_tasks.py`、`celery_app.py`：独立队列任务、补偿扫描和投递。
- `apps/api/app/domains/design_assets/operations.py`、`router.py`、`schemas.py`：完成上传后的投递、
  失败重试与派生证据查询。
- `apps/api/app/core/config.py`、环境模板：转换命令、超时和尝试次数等显式配置。
- `infra/model-derivation/`：固定 Blender LTS 运行时、无界面转换脚本和镜像入口。
- `infra/docker/docker-compose.local.yml`、`infra/production/docker-compose.yml`、本地启动脚本：
  单独 Worker 服务和 `model-derivation` 队列。
- `.github/workflows/`、`infra/production/scripts/`、生产 env/release 模板：第三个不可变镜像、
  腾讯云宿主机预检、发布、冒烟与回滚。
- `apps/api/tests/domains/design_assets/`、`tests/workers/`、`tests/deployment/`：状态机、幂等、
  安全、预算、注册和部署测试。
- `packages/api-client/`、管理端设计资产详情：重试 API 和派生报告契约。
- 规格索引和 MVP 主实施计划。

## 3. 关键实现决策

### 3.1 运行时隔离

- Blender 仅用于离线设计资产 ETL，不进入用户效果图的在线渲染链，也不恢复已删除的
  PBR/Blender 在线渲染、fallback 或 shadow 路径。
- API 镜像不安装 Blender。转换器使用独立镜像和 `model-derivation` 队列；Blender LTS 的
  patch 版本、下载地址与 SHA-256 在镜像落地步骤中固定。
- Worker 以 `--background --factory-startup --disable-autoexec` 启动 Blender，转换子进程通过
  参数数组执行，不启用 shell，不读取 FBX 内脚本，不访问外部贴图 URL。

### 3.2 转换器协议

- Worker 写入 `derivation-request-v1.json`，其中只包含本地输入路径、本地输出目录、冻结的
  profile 文档/hash 和任务身份；`source_content_hash` 标识不可变 FBX/ZIP 源包，
  `conversion_input_hash` 单独校验传给 Blender 的 FBX（ZIP 场景为解包后输入）；转换器只允许
  在该输出目录写文件。
- 转换器返回 `derivation-manifest-v1.json`，逐项声明 purpose、variant、相对文件名、MIME、
  网格/材质/贴图/图片指标和标准化 bounds；Worker 不信任声明值，重新计算文件哈希、大小并
  校验 GLB/WebP 文件头和可在服务侧复核的预算。
- 平台与导出 GLB 的标准坐标固定为米制 `Y-up`、`+Z` 正面、底面中心原点；Blender 内部
  `Z-up` 只属于转换实现，manifest 与数据库 bounds 必须使用 `min_m/max_m` 的平台坐标。
- Blender 脚本负责需要场景语义的转换：拒绝骨骼/动画/非静态网格，应用 transform/modifier，
  标准化单位与轴，生成 LOD、无贴图 `ai_control`、顶视图和外观参考图。

### 3.3 状态、幂等与存储

- 状态流转为 `queued -> processing -> completed|failed`；`current_stage` 细分 `downloading`、
  `extracting`、`converting`、`validating`、`uploading` 和 `finalizing`。
- 任务使用数据库行锁认领；重复 Celery 消息在 `processing/completed` 时不重复执行。失败任务
  仅通过显式重试重新排队，最多 3 次；定时扫描只补投 `queued` 任务，不隐式清空失败证据。
- 产物对象键包含租户、资产、版本、profile hash、purpose、variant 和内容哈希；重复执行产生
  同一对象键。所有门禁通过后才写 Artifact/ValidationReport 和成功 manifest。
- 下载和转换只使用 `TemporaryDirectory`；无论成功、失败或超时都关闭对象流并清理目录。
  对象存储与数据库无法跨系统事务时，允许留下可审计、可回收的内容寻址孤儿对象，但绝不
  发布未通过门禁的 Artifact 记录。

### 3.4 腾讯云生产运行约束

- 生产默认按无 GPU 的 Linux CPU Worker 实现；LOD、GLB 导出、顶视图和参考图生成不得依赖
  NVIDIA 驱动。Celery 固定 `concurrency=1`、`worker_prefetch_multiplier=1`，每次只启动一个
  Blender 子进程，避免与同机 API、PostgreSQL、Redis 和 MinIO/COS 客户端争抢内存。
- Blender 官方 Linux 发行包当前只提供 x64。生产发布前必须在腾讯云宿主机执行 `uname -m`、
  `nproc`、`free -b` 和 `df -B1` 预检；首个官方二进制镜像只允许在 `x86_64/amd64` 启动，
  ARM 实例不得依赖 QEMU 模拟运行，必须改用已通过同一固定样本集的原生 ARM 构建或更换
  x86_64 Worker。
- 模型 Worker 使用独立 Git SHA 镜像变量 `MODEL_DERIVATION_IMAGE`，纳入现有生产部署包的
  pull、启动、smoke、回滚和日志查看；API 镜像仍保持轻量。
- Worker 容器设置显式 CPU、内存、PID 和任务超时上限，固定单并发；Blender 作为子进程超时
  或被 cgroup 终止时，父 Worker 必须记录 `DERIVATION_RESOURCE_LIMIT` 或
  `DERIVATION_TIMEOUT`，不能拖垮 API/数据库容器。生产固定采用保守上限：宿主机至少
  4 vCPU / 8 GiB，转换容器限制 2 CPU / 4 GiB；不把服务器并发压力或资源峰值测试作为
  M2 验收项，后续如需调整必须单独评审配置和故障隔离影响。
- 临时工作区使用容器可写层中的专用目录，不挂持久卷、不使用会占用宿主内存的 `tmpfs`；
  启动和每任务执行前检查至少 3 GiB 可用空间。源包、解压总量和输出预算在写入过程中持续
  计数，成功或失败后删除整份任务目录。
- 模型源和产物通过同一 S3 兼容抽象访问腾讯云 COS；生产模型存储配置、virtual-hosted
  addressing、CAM 最小权限和 Bucket CORS 显式进入环境模板。现有 MinIO 仍可服务其他业务，
  不要求为了 M2 一次性迁移全部历史对象。
- 若当前单机实测无法给 Worker 保留上述资源，M2 不降低模型质量预算硬撑单机：保持同一
  Redis/数据库/COS 契约，把 `model-derivation` Worker 移到同地域独立 CVM，并限制安全组和
  CAM 权限；API、管理端和小程序契约无需变化。

## 4. 开发步骤

- [x] 复核 M0/M1 契约、Celery/Storage/部署现状和旧 Blender 在线链清理边界。
- [x] 冻结独立 Worker、转换器 I/O、任务状态、幂等、临时文件和对象键策略。
- [x] 实现转换器请求/manifest 类型、无 shell 子进程适配器和输出目录边界检查。
- [x] 实现任务认领、源对象流式落盘、ZIP 安全展开、转换调用和临时目录强制清理。
- [x] 实现 GLB/WebP 结构复核、Artifact Profile 容量/指标门禁、内容寻址上传和报告落库。
- [x] 实现 Celery 独立队列、完成上传后的直接投递与 `queued`/失联 Worker 补偿扫描。
- [x] 实现失败重试 API，并保持失败证据和最多 3 次尝试边界。
- [x] 实现 Blender LTS 独立镜像与静态 FBX 转换脚本，真实生成六类用途产物。
- [ ] 建立多类别无版权固定 FBX/ZIP 样本集，验证确定性、失败诊断、重试和无本地持久副本；
  当前仅完成构建期自生成立方体的 FBX/ZIP 双输入确定性冒烟。
- [x] 接入腾讯云生产 Compose/CI/CD，增加 x86_64、CPU/内存/磁盘预检、候选 Blender
  宿主机启动检查、资源限制、独立 COS 配置、发布和回滚装配。
- [ ] 在真实腾讯云宿主机完成预检、单样本功能冒烟、COS 读写/CORS/CAM、故障隔离和回滚
  验收；不执行服务器并发压力和资源峰值测试。
- [x] 同步 OpenAPI/client、管理端派生证据与重试入口，并完成迁移/后端/前端/部署验证。
- [x] 同步主计划、本计划状态、验证记录及 M3 前置条件。

## 5. 验证方式

```sh
cd apps/api && uv run pytest tests/domains/design_assets tests/workers/test_design_asset_tasks.py tests/workers/test_celery_registration.py
cd apps/api && uv run ruff check app/domains/design_assets app/workers/design_asset_tasks.py tests/domains/design_assets tests/workers/test_design_asset_tasks.py
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm run check:openapi-drift
npm --workspace packages/api-client run typecheck
npm run typecheck:admin
npm --workspace apps/admin-web run lint
npm --workspace apps/admin-web run validate:ui
docker compose -f infra/docker/docker-compose.local.yml config
docker compose -f infra/production/docker-compose.yml config
docker buildx build --platform linux/amd64 -f infra/model-derivation/Dockerfile \
  -t wangjia-sh-model-derivation:local-smoke --load .
docker run --rm --platform linux/amd64 --entrypoint /opt/blender/blender \
  wangjia-sh-model-derivation:local-smoke --version
npm run check:ai-render-retired-paths
git diff --check
```

真实转换验收还必须在固定镜像内执行 Blender 版本检查和 FBX 样本批处理，并对每次结果比较
manifest、文件 SHA-256、GLB 指标和临时目录残留。没有真实 Blender 样本执行记录时，不得将
“测试转换器通过”标记为 M2 完成。腾讯云生产验收还需记录宿主机架构和资源预检结果、
单样本转换成功、失败后的其他服务健康状态、COS 上传/读取以及镜像回滚结果；
服务器并发压力、CPU/内存峰值和性能耗时不属于本任务验收范围。

## 6. 上下游与兼容性

- M1 的源上传 API 和已入库 `queued` 任务保持兼容；M2 上线后由补偿扫描接管存量排队任务。
- 旧 `DesignAssetLod`、`plan_2d/preview/render` 上传 API 在本任务只读兼容，不作为新 Artifact
  的输入或成功依据；删除旧入口留给 M3 切换。
- 小程序独立仓库本任务无改动；M2 只产出满足预算的私有对象和 manifest，签名 URL、双 LOD
  加载、缓存和降级属于 M3。
- `ai_control` 是后续 AI 控制图生成的几何输入；`appearance_ref` 是外观参考，不把带贴图的
  `canonical` 或移动预览模型直接传给图片生成供应商。
- 真实源文件可能包含受版权保护模型与贴图，不提交到 Git；固定测试样本必须自建并记录许可。

## 7. 当前进度记录

2026-08-14 已完成实施前盘点和架构冻结。仓库具备 M1 的不可变源对象、DerivationJob、
Artifact、ValidationReport、Artifact Profile 和 Celery 基础；本机未安装 Blender、`gltfpack`
或 Assimp，因此首轮先实现可由测试转换器验证的 Worker 编排闭环，再落地固定 Blender LTS
镜像和真实 FBX 样本验收。该顺序不会把测试替身结果当作真实转换完成证据。

同日补充腾讯云部署要求：M2 将以 CPU-only、单并发独立镜像接入现有单机 Compose；生产镜像
必须先通过宿主机架构/资源预检和单样本功能冒烟。当前部署文档没有记录真实服务器的 CPU
架构、核数、内存和剩余磁盘，因此这些值必须由发布脚本现场采集，不能在代码中臆测为已满足；
不安排服务器并发压力或资源峰值测试。

首个实现步骤已完成：新增 `derivation-request-v1` / `derivation-manifest-v1` 严格契约、用途和
variant 完整性检查、输出目录/符号链接边界，以及无 shell、剥离云凭据、超时杀进程组的子进程
适配器。定向测试 `9 passed`，Ruff 通过；尚未接入真实 DerivationJob 和 Blender。

第二个实现步骤已完成：DerivationService 可行锁认领 `queued` 任务，重新核对不可变源对象的
大小/SHA-256，安全展开 ZIP 中唯一 FBX 和白名单贴图，在一次性目录调用转换器；随后重新解析
GLB/WebP、执行全部硬预算、按内容哈希上传对象与 manifest，并在单个数据库事务中登记
Artifact、ValidationReport、canonical 元数据和 `awaiting_review` 成功终态。失败统一收敛为
稳定错误码，临时目录在所有路径清理。相关定向测试累计 `23 passed`，Ruff 通过；当前仍由
测试转换器生成样本产物，尚未注册 Celery 或接入真实 Blender。

第三个实现步骤已完成：注册 `model-derivation` 独立队列、上传完成后的直接投递、定时补投
`queued` 任务和超时失联任务恢复；Worker 固定单并发、单预取、每任务回收子进程，并通过
行锁、attempt 上限和内容寻址对象键保持至少一次投递下的幂等。达到尝试上限的失联任务会
收敛为 `DERIVATION_ATTEMPTS_EXHAUSTED`，不会形成永久排队任务；未达到上限的任务恢复为
`queued` 并由补偿扫描重新投递。

第四个实现步骤已完成代码与本机构建验收：新增固定 Blender `4.5.12 LTS` / SHA-256 的
`linux/amd64` 非 root 镜像和无界面转换脚本。镜像构建时现场生成无版权二进制 FBX，真实导入、
CPU Cycles 渲染 WebP、导出 `canonical`/双 LOD/`ai_control`，并由后端同一门禁复核；构建成功，
同一源模型还会打包为 ZIP，经安全解包后执行第二次真实转换，并逐项比较全部产物 SHA-256；
FBX 与 ZIP 两条路径结果一致。镜像元数据为 `linux/amd64`、用户
`model-worker:model-worker`、大小 `706799663` 字节，容器内 `Blender --version` 返回
`4.5.12 LTS`。该生成立方体只证明运行时与基础确定性闭环，不替代多类固定 FBX/ZIP 样本集和
业务模型质量验收。

第五个实现步骤已完成：增加草稿版本失败任务的显式重试 API，重试前把原错误码、错误信息和
attempt 写入不可变 ValidationReport；源对象/profile 变化、已有产物或达到 3 次上限时拒绝
重试。管理端详情展示任务阶段、错误、派生产物和验证报告，并仅在有权限且满足条件时提供重试
操作。OpenAPI 和 `@tonycc/api-client` 已由后端 schema 重新生成。

腾讯云代码级接入已完成：生产 Compose 增加第三个不可变镜像、2 CPU / 4 GiB / 256 PID、
`no-new-privileges`、能力清空、健康检查和单并发；发布/首次启动/回滚/恢复脚本纳入该 Worker，
并在应用切换前执行宿主机架构、4 vCPU、8 GiB、3 GiB Docker 盘预检及候选 Blender 启动检查。
API 与 Worker 通过独立 `DESIGN_MODEL_COS_*` 配置访问私有 COS，地域级 endpoint 强制
virtual-hosted addressing；操作手册已补充 Bucket/CORS/CAM、三镜像和排障步骤。尚未取得真实
腾讯云服务器预检记录或 COS 凭据，故真实 CORS/CAM、单样本功能冒烟、故障隔离和生产回滚
保持未验收；服务器并发压力和资源峰值测试已按产品决策移出验收范围。
首次从历史两镜像 release 回滚时，脚本会将 `MODEL_DERIVATION_ENABLED=false` 写入规范化
release，停止并移除候选模型 Worker，只恢复旧 API/Admin/通用 Worker/Beat，避免旧 release
缺少第三个镜像变量导致回滚解析失败。

最终代码级验证（2026-08-14）：后端全量 `2320 passed`，管理端全量 `126 passed`；完整 Ruff、
管理端 TypeScript/ESLint/UI 契约、API client/shared-contracts typecheck、Shell 语法、生产
Compose 展开、OpenAPI 漂移、旧在线渲染链静态退出检查（903 个跟踪文件、17 条最小
allowlist）和 `git diff --check` 均通过。`linux/amd64` 镜像完成直接 FBX 与 ZIP 解包输入的真实
Blender 转换、服务端门禁及逐产物哈希一致性检查。

M3 可以基于当前 Artifact/manifest 契约设计签名 URL、双 LOD 加载与降级，但不得把 M2 标记为
已完成或进入生产发布，直至多类别固定样本通过质量/确定性验收，并在真实腾讯云服务器完成
宿主机预检、单样本功能冒烟、COS 读写与小程序域名/CORS、CAM 最小权限、故障隔离和回滚
演练。服务器并发压力和资源峰值测试不再是 M2 或 M3 的前置条件。
