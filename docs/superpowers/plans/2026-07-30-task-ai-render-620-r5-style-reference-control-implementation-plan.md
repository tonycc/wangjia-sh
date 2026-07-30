# AI-RENDER-620 R5：真实 style_ref 三图控制实施计划

状态: 已完成（2026-07-30；真实供应商视觉效果转 R8）

任务编号：AI-RENDER-620-R5

上级计划：[AI-RENDER-620 真实户型输入保真与三图风格控制整改实施计划](2026-07-29-task-ai-render-620-input-fidelity-style-ref-implementation-plan.md)

## 1. 本次目标

为新建任务建立可审核、可停用、可冻结、可回放的二维风格参考资产，并把经审核的单张
`style_ref` 作为第三张主模型输入。发送顺序固定为 `whitebox → semantic → style_ref`；
`instance` 只作为 `quality_only` 留痕，不发送主模型。历史双图任务按冻结的
`control-bundle-v1` 回放，不补写风格图。

本步骤不执行真实付费供应商调用，不修改 R6 的强度/能力最终裁决，不改变 Q3=`shadow`
和 recovery=`off`。

## 2. 审计结论

- 当前数据库只有 StyleTemplate 和 StyleKit，没有独立二维风格资产实体；管理端风格模板
  页面只能编辑名称、启用状态和 Prompt。
- 当前 `ControlBundle` 固定为 `control-bundle-v1`，只构建 whitebox/semantic；角色
  词表和 Ali 多图发送适配已经支持 `style_ref`，可复用其既有按序多图协议。
- SceneSpec V2 已冻结 Prompt、相机和输入合同，但没有风格资产快照。worker 运行时也
  无法从冻结证据得到对象路径、内容 hash 和授权状态。
- 现有 API 没有通用管理端文件上传能力。R5 采用受限 JSON base64 图片上传：后端限制
  大小、解码图片并验证 MIME/尺寸后写对象存储，避免引入 multipart 新依赖或允许任意
  外部 URL 下载。

## 3. 冻结决策

- 新增 `style_reference_assets`，内容不可原地替换；相同模板/房间族的新图片生成递增
  revision。被引用资产只允许改审核/启停状态。
- 状态词表固定：`draft|active|inactive`、`pending|approved|rejected`、
  `pending|approved|rejected`（license）。只有三项均满足 active/approved/approved
  才可冻结。
- 一个模板/房间族可保留最多 3 张 active+approved 资产；新任务按 revision 降序、
  ID 稳定兜底冻结一张。优先精确 room family，其次 `all`。
- 新增 `StyleReferenceSnapshotV1` 到 SceneSpec V2 design 层，包含资产、revision、
  object path/hash、尺寸、状态、授权和房间适配；历史 V2 字段可空。
- 新建任务冻结 `style_reference_mode=dual_fallback|required` 和
  `style-reference-recipe-v1`。默认 `dual_fallback`；缺资产时冻结无 style_ref 的
  v2 bundle，不在 worker 中临时换图。`required` 缺资产时建单冻结阶段失败。
- `ControlBundleV2` hash 纳入 schema、顺序、role、delivery、content hash、尺寸和
  实际参数；旧 v1 hash 规则保留。主模型顺序固定 whitebox、semantic、style_ref，
  instance 固定 quality_only。
- Prompt 明确图 1/2 是结构事实，图 3 只控制材料、颜色、灯光、软装与审美，不得覆盖
  门窗、墙体、房间形状、家具数量/位置和相机。

## 4. 实施步骤

- [x] 审计 StyleTemplate、SceneSpec V2、ControlBundle、pipeline、供应商与管理端链路。
- [x] 新增 ORM model、Alembic migration、repository/service、图片校验与对象存储上传。
- [x] 新增管理 API、OpenAPI 契约和风格模板管理端资产入口。
- [x] 新增 StyleReferenceSnapshotV1、房间族选择和建单冻结逻辑。
- [x] 升级 ControlBundleV2，加入 style_ref:model_input 与 instance:quality_only。
- [x] 按冻结版本兼容重建 v1/v2 bundle，并固定三图供应商请求顺序和请求 fixture。
- [x] 增加配置开关、缺图 dual_fallback/required 语义和 Prompt 三图职责。
- [x] 执行 model/migration、pytest、Ruff、OpenAPI/API client、管理端 typecheck/lint/UI。
- [x] 同步上级计划、主计划和规格索引状态。

## 5. 影响模块

- 数据库：`apps/api/app/db/models.py`、`app/db/migrations/versions/`。
- 风格域：`apps/api/app/domains/styles/`、`apps/api/app/domains/admin/router.py`。
- 冻结与渲染：`domains/scenes/schemas_v2.py`、`freezing.py`、
  `rendering/control_bundle.py`、`pipeline.py`、`config_freeze.py`、`prompt.py`。
- 供应商：`integrations/ai_render/ali_multimodal.py` 和能力/preflight 测试。
- 管理端：`apps/admin-web/src/api/client.ts`、`views/style-templates/index.vue`。
- 契约：OpenAPI 和生成 API client。

## 6. 验证与退出条件

- 上传非法、超限、MIME 不符图片被拒绝；合法图片的字节、hash、尺寸和对象路径一致。
- 未审核/已停用/授权未通过资产不能冻结；已冻结任务不受后续状态变化影响。
- 有合格资产时新任务的 SceneSpec、ControlBundle 和供应商请求都能对账第三张
  style_ref；无资产时严格按冻结模式 fallback 或前置失败。
- ControlBundleV2 的顺序、delivery、尺寸和 hash 可重复；旧 v1 任务仍能回放。
- 管理端可按模板/房间族上传、查看、审核、停用并预览风格图。
- 不调用真实付费供应商；真实消费与视觉效果归 R8。

## 7. 完成记录

- `style_reference_assets`、审核/启停 API、管理端上传预览与房间族管理已完成；图片统一
  规范化为私有 PNG，并冻结 ID、revision、hash、对象路径、尺寸和授权状态。
- 新任务冻结 `control-bundle-v2` 与 `style-reference-recipe-v1`；主模型输入顺序固定为
  `whitebox → semantic → style_ref`，`instance` 只上传为 `quality_only`。历史 v1
  任务仍按双图历史 hash 规则重放。
- Prompt 已固定三图职责；`dual_fallback|required` 缺图语义在建单前冻结，worker 不会
  临时换图。Q3 保持 `shadow`，recovery 保持 `off`。
- R5 受影响后端回归 `259 passed`；Ruff、OpenAPI drift、API client typecheck、管理端
  typecheck/lint/UI 契约及 `77` 项管理端测试通过。R5 迁移从前一 revision 独立升级至
  head 成功；本地 Docker daemon 未运行，未执行本地 PostgreSQL 全链迁移。
- 全量后端回归首次结果为 `2184 passed, 11 failed`；其中 7 项 R5 能力/兼容断言已修复
  并纳入上述 259 项回归。剩余 4 项均为未改动的 `tests/scripts/test_eval_lib.py`
  离线 fixture 开口解析失败，单独运行可复现，未在 R5 中扩大范围修复。
