# 任务级实施计划：OPT1-1 openai_images 适配器控制链修复

- 日期：2026-07-04
- 状态：已完成（2026-07-05）
- 所属计划：[AI 渲染链路优化阶段一](2026-07-04-ai-render-optimization-stage1-plan.md)
- 对应问题：优化方案 §2 问题 #1 —— openai_images 适配器完全忽略 `request.prompt` 与 `control_image_bytes`，租户配置该协议时几何忠实链路静默失效

## 任务编号与名称

OPT1-1：openai_images 适配器控制链修复（prompt 直传 + 控制图 multipart edits + 冲突显式报错）

## 涉及文件

- `apps/api/app/integrations/ai_render/openai_images.py` —— 主要改动
- `apps/api/tests/` 下 openai 适配器现有测试文件 —— 扩展断言（动手时定位确切文件名）
- （预计不改）`integrations/ai_render/factory.py`、`base.py`、`domains/rendering/pipeline.py` —— 协议与调用方保持不变

## 具体开发步骤

- [x] 1. prompt 直传：`_build_request` 改为优先使用 `request.prompt`（非空时），为空时回退现有 `_build_prompt` 英文兜底；`request.negative_prompt` 非空时以「。避免出现：…」形式并入 prompt 尾部（OpenAI Images API 无 negative_prompt 参数）。
- [x] 2. 控制图分支重写：删除现有基于 `request.control_maps` 的 JSON `images` 分支（该字段管线从未填充，且 edits 接口不接受该 JSON 形态）；改为 `request.control_image_bytes` 非空时走 `/images/edits`，multipart form 上传——文件字段 `image[]`（filename、bytes、`request.control_image_mime`），表单字段 model / prompt / size / quality / n（output_format 仅在 generations 支持时保留，动手时按 API 文档核对）。
- [x] 3. edits URL 推导：base_url 模式 → `{base}/images/edits`；full_url 模式 → 配置地址以 `/images/generations` 结尾时替换为 `/images/edits`，否则在需要控制图时抛 `AiRenderError`（中文信息提示改用 base_url 模式）；推导结果过 `validate_public_https_url`。
- [x] 4. 无控制图路径回归保持：仍走 `/images/generations` JSON，响应解析（b64_json）两条路径共用，不改。
- [x] 5. 测试：新增/扩展断言——(a) request.prompt 出现在请求体且优先于兜底 prompt；(b) negative_prompt 已并入；(c) 有控制图时请求为 multipart 且含 `image[]` 与表单字段；(d) full_url→edits 推导正确；(e) full_url 非标准地址 + 控制图 → AiRenderError；(f) 无控制图时 generations JSON 回归不变。
- [x] 6. 全量验证并更新主计划与本计划状态。

## 验证方式

```sh
cd apps/api && uv run pytest tests -k "openai" -q
cd apps/api && uv run pytest -q          # 受影响面小，仍跑全量兜底
cd apps/api && uv run ruff check .
```

## 可能影响的上下游模块

- **上游**：`RenderPipeline._render_scenes` 已按协议传 `prompt`/`control_image_bytes`，无需改动；`RenderPromptBuilder` 输出自此对 openai 协议生效（出图 prompt 语言从英文兜底变为中文构建 prompt——属预期修复，非破坏性）。
- **下游**：无 API 契约 / DB / OpenAPI 变更，无需重导 openapi.json 或再生成 api-client；管理端模型配置界面无字段变化。
- **行为变化提示**：配置了 openai_images 协议的租户，修复后出图将开始受控制图与中文 prompt 约束，效果会发生可感知变化（这正是本任务目的），上线说明中需注明。

## 偏离处理

开发中如发现 edits 接口对 gpt-image 系列的参数签名与本计划步骤 2 假设不符（如文件字段名、output_format 支持），先更新本文件相应步骤再继续实现。
