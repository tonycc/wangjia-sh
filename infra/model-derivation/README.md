# 设计模型派生 Worker 镜像

该目录构建独立的 CPU-only `model-derivation` Worker。镜像固定 Blender 4.5.12 LTS 官方
Linux x64 包及 SHA-256，不进入 API 镜像，也不属于用户效果图在线渲染链。

镜像拆为两层：

- `Dockerfile.blender-runtime`：仅下载并安装固定 Blender LTS 到 `/opt/blender`，按版本号
  发布为 `wangjia-sh-blender-runtime:4.5.12`。
- `Dockerfile`：内联同名 `blender-runtime` stage（verify/本地可自包含构建）；生产构建用
  `build-contexts` 把该 stage 替换为已发布的基础镜像，再叠加 Python Worker 与业务源码，
  发布为 `wangjia-sh-model-derivation:<git-sha>`。

## 构建约束

- 仅支持 `linux/amd64`；ARM 腾讯云实例不得通过 QEMU 承载生产转换。
- OBJ 输入固定按 `Y-up`、`-Z` 前方解释；因为 OBJ 不含单位元数据，转换器会在 m/cm/mm 三种常见
  单位中选择最接近单品家具尺度的一种并写入标准化矩阵。需要材质和贴图时使用包含一个 OBJ 主模型
  及其 MTL/本地贴图依赖的 ZIP，依赖路径大小写必须精确匹配；Windows 导出的反斜杠路径（如
  `maps\x.jpg`）按 `/` 解析。FBX 根空节点上的轴向旋转与缩放会先烘焙进网格再删除空节点。
- 镜像构建会生成一个无版权立方体 FBX 和 OBJ/MTL，并分别通过直接 FBX、FBX ZIP、直接 OBJ
  和 OBJ ZIP 四条路径真实执行六类用途派生；后端使用相同门禁复核产物，并对同源直接输入与
  ZIP 输入逐项比较 SHA-256。OBJ ZIP 还包含自生成的 5000×2 PNG 和 12 个材质，并强制检查
  canonical 纹理自动缩小到 4096、毫米单位自动归一化到米、LOD1/LOD2 材质分别收敛到 8/4
  以内。任一 Blender API、WebP、GLB、材质纹理、预算、ZIP 哈希隔离或确定性检查失败都会中止构建。
- 多类别固定样本集（`sample_catalog.py`，版本 `design-model-sample-set-v2`）在构建期由
  `generate_sample_library.py` 程序化生成，覆盖沙发、椅子、桌类、床、衣柜、灯具、茶几
  七个语义类别，跨越 FBX、OBJ、FBX ZIP、OBJ ZIP 四种输入路径与 m/cm/mm 三种单位，并含带
  变换根空节点的 FBX 与反斜杠贴图路径 OBJ ZIP 两个回归样本；
  `run_sample_acceptance.py` 将每个正样本经真实转换边界连续转换两次并逐产物比较 SHA-256，
  校验冻结的 canonical bounds 与全部服务端门禁，对带贴图样本额外检查 canonical 纹理保留，
  两个负样本（动画 FBX、多主模型 ZIP）必须分别以 `DERIVATION_STATIC_MESH_REQUIRED` 和
  `SOURCE_ARCHIVE_MODEL_COUNT_INVALID` 拒绝。验收结束后删除全部本地样本与产物副本，并将
  JSON 验收报告写入构建日志。所有样本均为程序化生成，无第三方版权资产。
- 运行时使用非 root 用户，固定消费 `model-derivation` 队列，单并发、单预取，并在每个任务后
  回收 Celery 子进程。

本地或 CI 构建：

```sh
docker buildx build --platform linux/amd64 \
  -f infra/model-derivation/Dockerfile.blender-runtime \
  -t wangjia-sh-blender-runtime:4.5.12 .
docker buildx build --platform linux/amd64 \
  -f infra/model-derivation/Dockerfile \
  --build-context blender-runtime=docker-image://wangjia-sh-blender-runtime:4.5.12 \
  -t wangjia-sh-model-derivation:local .
```

本地开发默认无需单独执行上述命令。仓库根目录的 `npm run start:local` 会先构建
`blender-runtime`，再通过 `infra/docker/docker-compose.local.yml` 的 `model-derivation`
profile 用 `additional_contexts` 复用该基础镜像并启动 Worker；可用
`scripts/start-local.sh --no-model-derivation` 临时跳过。模型源与派生产物默认读写本地
MinIO，容器不挂载源文件或产物持久目录。

真实业务源文件与测试样本不得写入镜像。生产源/产物由父 Worker 通过私有 COS 读写，Blender
子进程只接收无凭据的单任务本地目录。
