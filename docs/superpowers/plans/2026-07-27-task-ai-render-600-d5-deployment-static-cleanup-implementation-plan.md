# AI-RENDER-600 D5 部署依赖与静态清理实施计划

状态: 已完成（2026-07-27）

任务编号：AI-RENDER-600 / D5

任务名称：部署依赖与旧链静态退出收口

上位计划：[AI-RENDER-600 阶段 D AI 唯一在线链切换实施计划](2026-07-27-task-ai-render-600-ai-only-online-cutover-implementation-plan.md)

清理清单：[AI-RENDER-600 阶段 D 清理清单](2026-07-27-task-ai-render-600-cleanup-checklist.md)

## 1. 目标与边界

本任务删除部署与脚本中的旧链残留，建立可在本地和 CI 重复执行的全仓静态退出检查，并对历史文档、migration、负向测试、Q0-Q3 shadow 质量语义、glTF PBR 材质和前端 CSS/Three.js shadow 建立最小 allowlist。

本任务不删除 Q0-Q3 质量评测的 `shadow` 语义，不删除 glTF 标准 PBR 材质解析或 Three.js 阴影，不执行 C9-R1、真实渲染、灰度或生产部署。

## 2. 审计结论

- [x] 生产 Compose、API/Admin Dockerfile、环境变量模板和生产部署手册不存在 Liblib、旧 Refiner、单图控制、Blender 或 PBR 渲染依赖与凭证。
- [x] Python/npm 依赖清单不存在 Blender、`bpy`、Pyrender、Liblib 或旧 Refiner 依赖。
- [x] 发现 `apps/api/scripts/gen_furniture_photos.py` 仍以“不可执行归档脚本”形式保留 Liblib 历史接口，应删除并把来源说明保留在文档审计链。
- [x] 当前 CI 未执行旧链全仓静态退出断言，泛化 `pbr|shadow|wireframe` 扫描会误报质量链、glTF 和 UI 语义，需要显式分类 allowlist。

## 3. 涉及文件或模块

- `apps/api/scripts/gen_furniture_photos.py`
- `scripts/check-ai-render-retired-paths.mjs`
- `scripts/ai-render-retired-path-allowlist.json`
- `package.json`
- `.github/workflows/deploy.yml`
- `apps/api/tests/deployment/`
- `docs/runbooks/`
- AI-RENDER-600 阶段计划、清理清单、MVP 主计划、规格索引和项目进度

## 4. 实施步骤

- [x] 审计部署镜像、环境模板、运行手册、依赖清单和全仓关键词命中。
- [x] 创建本任务级实施计划并挂接上位 D5 任务。
- [x] 删除 Liblib 家具贴图归档脚本，保留非可执行的历史来源说明。
- [x] 实现全仓旧链静态扫描和最小 allowlist，区分旧渲染链与保留质量/UI/glTF 语义。
- [x] 将静态扫描接入根 npm script 和生产部署 CI verify。
- [x] 增加部署镜像、依赖和扫描器 fail-closed 回归测试。
- [x] 更新生产发布手册，明确发布前静态退出检查和允许残留边界。
- [x] 执行静态扫描、部署测试、全量后端测试/Ruff、前端验证、依赖锁与密钥扫描。
- [x] 同步 D5、清理清单、MVP 主计划、规格索引和项目进度状态。

## 5. 验证方式

```sh
npm run check:ai-render-retired-paths
cd apps/api && uv run pytest tests/deployment
cd apps/api && uv run pytest
cd apps/api && uv run ruff check .
npm run typecheck:admin
npm run typecheck:wechat
npm run lint:admin
npm run lint:wechat
npm run check:openapi-drift
git diff --check
```

依赖锁与密钥扫描使用仓库内静态检查加受控正则扫描；不打印 `.env` 实值，不扫描未跟踪的用户在途文件。

## 6. 上下游影响

- D6-A 可复用静态退出门禁，证明自动化 E2E 运行在唯一 AI 链部署包上。
- 历史 migration、准入记录、负向协议测试继续保留，不因关键词命中被删除。
- 生产部署工作流在构建镜像前 fail-closed，旧协议或旧渲染装配重新进入跟踪文件时阻止发布。

## 7. 完成条件

1. 部署镜像、环境模板、运行手册和依赖清单不含旧链依赖或凭证。
2. 运行代码与配置中的旧链标识零命中；所有泛化关键词残留均由最小 allowlist 给出原因。
3. 静态扫描已接入 CI，并有“当前仓库通过、注入旧标识失败”的回归。
4. 全部验证通过，相关计划和进度文档同步到下一项 C9-R1。

## 8. 验证结果

- 全仓旧链与高置信度密钥扫描：`1037` 个 Git 跟踪文件、`16` 条最小 allowlist 规则通过。
- 部署与扫描器定向回归：`20 passed`；Quality VLM 删除协议拒绝回归同时被全量测试覆盖。
- 后端全量：`1979 passed`，`187 warnings`；Ruff 全量通过。警告均为现有 HTTP 422、JWT 测试密钥长度和 Pillow API 弃用提示。
- 管理端/小程序 typecheck、lint、UI/项目契约验证通过。
- API client、shared-contracts typecheck 和 OpenAPI drift check 通过。
- npm lock dry-run、生产 Shell 语法、Compose 配置和 `git diff --check` 通过。
- 未执行真实部署、真实供应商调用或图片生成。
