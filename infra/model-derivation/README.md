# 设计模型派生 Worker 镜像

该目录构建独立的 CPU-only `model-derivation` Worker。镜像固定 Blender 4.5.12 LTS 官方
Linux x64 包及 SHA-256，不进入 API 镜像，也不属于用户效果图在线渲染链。

## 构建约束

- 仅支持 `linux/amd64`；ARM 腾讯云实例不得通过 QEMU 承载生产转换。
- OBJ 输入固定按 `Y-up`、`-Z` 前方解释；因为 OBJ 不含单位元数据，转换器会在 m/cm/mm 三种常见
  单位中选择最接近单品家具尺度的一种并写入标准化矩阵。需要材质和贴图时使用包含一个 OBJ 主模型
  及其 MTL/本地贴图依赖的 ZIP，依赖路径大小写必须精确匹配。
- 镜像构建会生成一个无版权立方体 FBX 和 OBJ/MTL，并分别通过直接 FBX、FBX ZIP、直接 OBJ
  和 OBJ ZIP 四条路径真实执行六类用途派生；后端使用相同门禁复核产物，并对同源直接输入与
  ZIP 输入逐项比较 SHA-256。OBJ ZIP 还包含自生成的 5000×2 PNG 和 12 个材质，并强制检查
  canonical 纹理自动缩小到 4096、毫米单位自动归一化到米、LOD1/LOD2 材质分别收敛到 8/4
  以内。任一 Blender API、WebP、GLB、材质纹理、预算、ZIP 哈希隔离或确定性检查失败都会中止构建。
- 运行时使用非 root 用户，固定消费 `model-derivation` 队列，单并发、单预取，并在每个任务后
  回收 Celery 子进程。

本地或 CI 构建：

```sh
docker buildx build --platform linux/amd64 -f infra/model-derivation/Dockerfile .
```

本地开发默认无需单独执行上述命令。仓库根目录的 `npm run start:local` 会通过
`infra/docker/docker-compose.local.yml` 的 `model-derivation` profile 构建并启动该镜像，等待
Worker 健康后再继续；可用 `scripts/start-local.sh --no-model-derivation` 临时跳过。模型源与
派生产物默认读写本地 MinIO，容器不挂载源文件或产物持久目录。

真实业务源文件与测试样本不得写入镜像。生产源/产物由父 Worker 通过私有 COS 读写，Blender
子进程只接收无凭据的单任务本地目录。
