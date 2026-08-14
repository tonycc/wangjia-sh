# 设计模型派生 Worker 镜像

该目录构建独立的 CPU-only `model-derivation` Worker。镜像固定 Blender 4.5.12 LTS 官方
Linux x64 包及 SHA-256，不进入 API 镜像，也不属于用户效果图在线渲染链。

## 构建约束

- 仅支持 `linux/amd64`；ARM 腾讯云实例不得通过 QEMU 承载生产转换。
- 镜像构建会生成一个无版权立方体 FBX，分别通过直接 FBX 和 ZIP 安全解包路径真实执行六类
  用途派生，并用后端相同门禁复核和逐项 SHA-256 比较；任一 Blender API、WebP、GLB、预算、
  ZIP 哈希隔离或确定性检查失败都会中止构建。
- 运行时使用非 root 用户，固定消费 `model-derivation` 队列，单并发、单预取，并在每个任务后
  回收 Celery 子进程。

本地或 CI 构建：

```sh
docker buildx build --platform linux/amd64 -f infra/model-derivation/Dockerfile .
```

真实业务源文件与测试样本不得写入镜像。生产源/产物由父 Worker 通过私有 COS 读写，Blender
子进程只接收无凭据的单任务本地目录。
