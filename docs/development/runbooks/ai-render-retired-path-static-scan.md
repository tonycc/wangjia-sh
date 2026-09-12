# AI 渲染旧链静态退出检查

本检查用于阻止已删除的在线 PBR/Blender 渲染链、Liblib、旧 Refiner、单图控制兼容和旧资产变体重新进入可发布代码。生产部署 CI 在构建镜像前执行：

```sh
npm run check:ai-render-retired-paths
```

扫描范围为 Git 跟踪的文本文件，因此不会读取或输出本地 `.env`、未跟踪标注文件或其他个人在途内容。扫描同时检查常见私钥、GitHub Token、云访问密钥和供应商 `sk-` 密钥格式。

## Fail-closed 规则

以下标识在运行代码、配置、脚本、部署文件和依赖清单中不得出现：

- Liblib 与已删除 `openai_images` 协议。
- `render_refiner_model_name`、`_maybe_refine`。
- `control_image_bytes` 单图兼容。
- `ai_enhanced` 旧资产变体。
- 在线 Blender、旧 PBR pipeline 和旧双链 shadow 装配标识。

新增命中默认失败。不得通过改名、拆字符串或扩大目录 allowlist 绕过检查；仍有业务价值的能力应先证明属于新链，再使用语义明确的当前命名。

## 允许残留

允许残留集中维护在 `scripts/ai-render-retired-path-allowlist.json`，每条规则必须限定路径、词项并写明原因。当前只允许：

- `docs/` 中的历史规格、计划、准入记录和报告。
- Alembic 历史 migration。
- 已删除协议的负向测试和质量规则 fixture。
- Q0-Q3 质量评测使用的 `shadow`、`wireframe` 语义。
- glTF 2.0 PBR 材质字段。
- CSS、Element Plus 和 Three.js 的界面/光照 shadow。
- `infra/model-derivation/` 中 ASSET-MODEL-003 使用的固定 Blender LTS，以及独立 Worker 的最小配置/部署装配。它只执行离线设计资产 ETL；API Dockerfile 和在线 rendering 领域仍禁止 Blender。
- `apps/../development/api-integration/scripts/run_appearance_fidelity_eval.py` 仅允许说明文字中的 blender 一词；该脚本不内嵌真实 Blender 派生。

高置信度密钥命中不允许通过历史文档、migration 或测试 allowlist 放行。新增允许项时应先收窄到单文件或最小目录，并补充回归测试。

## 排查方式

扫描失败会输出文件、行号和词项分类，不输出整行内容。逐项确认：

1. 属于可执行旧链时删除实现和调用。
2. 属于命名误导时改为当前业务语义。
3. 确属必须保留的历史或标准术语时，以最小路径更新 allowlist 并记录原因。

修复后重新运行静态检查、部署测试和 `git diff --check`。
