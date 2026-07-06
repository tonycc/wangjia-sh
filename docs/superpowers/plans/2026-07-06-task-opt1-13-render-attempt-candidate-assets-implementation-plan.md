# 任务级实施计划：OPT1-13 RenderAttempt 调用留痕 + 候选资产模型

- 日期：2026-07-06
- 状态：已完成（2026-07-06）——全量 786 tests passed + ruff 干净 + migration 往返验证
- 所属计划：[AI 渲染链路优化阶段一](2026-07-04-ai-render-optimization-stage1-plan.md)
- 对应问题：方案 S7（调用留痕）+ S10（候选资产）；执行顺序在 OPT1-9 之前（评测的参数/耗时/成本以 RenderAttempt 为数据源）
- 顺序说明：OPT1-8 完成后按阶段计划推荐顺序进入 OPT1-13/14（M1a 收尾），非数字序的 OPT1-9

## 现状事实（已核对代码）

- **资产路径无 attempt 维度**：`render-jobs/{job}/scenes/{scene}.{ext}`（pipeline.py `_asset_path`），重试覆盖旧图；控制图 `render-jobs/{job}/control-maps/{scene}.png` 同样覆盖——重试间管理员可能改模型/尺寸，控制图内容会变，旧留痕的 hash 将对不上现存文件。
- **`AiRenderResult` 无 usage/seed**（base.py）：ali 适配器解析过 `payload["usage"]` 但只为取宽高后丢弃；openai 的 gpt-image-1 响应带 token usage，当前未读。两适配器响应均无 seed（能力发现随 OPT1-11）。
- **质检拒绝时图已在对象存储**：pipeline 顺序是 `_check_render_result`（字节校验）→ `_store_render_result`（**上传**）→ `_check_asset` → 抛 `QualityCheckError` → scene FAILED——图已上传但无 RenderAsset 行指向它，**现状就产生孤儿存储对象**。这正是 S10 rejected 候选资产的形状。
- **`RenderAsset` 无 status，`RenderScene` 无 selected_asset_id**；消费端与管理端共用 `service._to_render_scene_schema`，assets 全量返回。
- **`Storage` Protocol 只有 `put_bytes`，无 delete**——rejected 清理任务需先扩展存储层。
- **watchdog 收敛点现成**：`reclaim_expired_scene_leases` 重置超租约场景——残留 RUNNING attempt 在此转 INTERRUPTED 顺理成章。
- 质检是本地启发式（BasicQualityChecker），非 VLM——阶段一只写 generation 类 attempt，quality_vlm 枚举预留（OPT3-1 接入）。
- 适配器同步阻塞（OPT1-5 定稿），pipeline session 本就逐步 commit——write-ahead 独立 commit 无事务纠缠。
- `AiModelConfig.parameters_json` 是单价快照的自然来源（约定键，未配置则 null）；密钥仅存 `api_key_ciphertext`，模型配置快照复制非密钥字段即天然不含密钥。
- migration 链头：a3b8d5e7f912（OPT1-7 台账）。

## 设计定案

### A. RenderAttempt 模型 + migration

- 新表 `render_attempts`：`id`(36)、`render_scene_id` FK、`attempt_type`(String16: generation | quality_vlm)、`attempt_no`(Integer)、`status`(String16: RUNNING | SUCCEEDED | FAILED | QUALITY_REJECTED | INTERRUPTED)、`model_protocol`、`model_name`、`model_params_json`(JSON)、`prompt`(Text)、`negative_prompt`(Text)、`control_image_hash`(String64, sha256, nullable)、`seed`(nullable)、`provider_request_id`(nullable)、`started_at`/`finished_at`(tz)、`duration_ms`(Integer, nullable)、`error_code`(String64, nullable)、`usage_json`(JSON, nullable)、`unit_price_snapshot_json`(JSON, nullable)、`asset_id`(String36, nullable) + TimestampMixin。
- 唯一约束 `(render_scene_id, attempt_type, attempt_no)`；索引 `render_scene_id`。
- **payload 留痕取"语义等价字段集"（偏离记录）**：S7 原文"完整请求 payload 或其对象存储指针"，定稿存 prompt/negative_prompt/model_params_json/control_image_hash——同一信息、可查询，且天然满足两条四轮红线（**禁存 API key/Authorization**：快照只复制 AiModelConfig 非密钥字段；**base64 图不入 JSON**：控制图只存 sha256）。完整 HTTP payload 可由字段集重建。
- attempt_no 分配：同 scene 同 type 查 `max+1`；场景原子抢占已保证单执行者，唯一约束兜底竞态。

### B. write-ahead 与终态（fencing 用状态条件，不引入新 token）

- 抢占成功后、构建完控制图与 prompt、**调 renderer 前**：插入 RUNNING 行（started_at=now）+ 独立 commit——外部调用前崩溃亦有痕。
- 终态一律条件更新 `UPDATE ... WHERE id=:id AND status='RUNNING'`：成功 → SUCCEEDED（finished_at/duration_ms/provider_request_id/usage_json/seed/asset_id）；`AiRenderError` → FAILED + error_code（异常类名）；`QualityCheckError` → QUALITY_REJECTED。rowcount=0 = 已被 watchdog 收敛为 INTERRUPTED，不覆写——attempt 行只有创建者与 watchdog 两个写者，状态条件即 fencing，无需 claim_token。
- **残留 RUNNING 收敛**：`reclaim_expired_scene_leases` 重置场景的同一事务里，把该 scene 的 RUNNING attempts 置 INTERRUPTED + finished_at。时序自洽：旧执行者仍在租约内则不会被 reclaim；被 reclaim 后返回则条件更新 no-op、场景层 fencing 同时拦住资产。
- attempt 与场景 fencing 的关系：attempt 是"调用发生过"的事实记录，写入不经场景 claim_token;但被 fenced 的执行者其 attempt 必已被收敛为 INTERRUPTED（reclaim 先行），无泄漏窗口。

### C. AiRenderResult 增量 + 适配器透传

- `AiRenderResult` 加 `usage_json: dict | None = None`、`seed: int | None = None`（additive，现有构造点不破）。
- ali：`payload["usage"]` 整体透传（现已解析，只是丢弃）；openai：`payload["usage"]` 透传。seed 两家现无 → None，OPT1-11 能力发现后接。
- 单价快照：pipeline 构建时从 renderer 对应的模型配置取 `parameters_json` 里的价格键（约定 `unit_price`，未配置存 null）——成本 = usage × 单价按查询时计算，**两者都存**（四轮 S7：价格会变，快照定格调用时刻）。pipeline 现拿不到 AiModelConfig——worker 构建 renderer 时把快照（protocol/model/params）一并传入 pipeline（新参数 `model_snapshot: dict | None`），测试 Fake 传 None。

### D. 候选资产模型

- migration：`render_assets` 加 `status: String(16) NOT NULL server_default 'selected'`（candidate | selected | rejected；存量行随 server_default 回填 selected）；`render_scenes` 加 `selected_asset_id: String(36) NULL`——**不加 FK**（assets→scenes 已有外键，反向再加成环；sqlite 测试 create_all 不支持 use_alter 后置约束。应用层维护，理由随注释）。
- 存储路径加 attempt 维度：资产 `render-jobs/{job}/scenes/{scene}/{attempt_no}.{ext}`；控制图 `render-jobs/{job}/control-maps/{scene}/{attempt_no}.png`（**偏离记录**：S10 只说资产路径，控制图同步加——重试间配置可变，控制图内容随之变，不加则旧 attempt 的 control_image_hash 指向已被覆盖的文件）。
- 成功路径：资产落库带 `status='selected'` + 回写 `scene.selected_asset_id` + attempt.asset_id（阶段一单 attempt 即 selected，择优随 OPT3-1 VLM / OPT2-7 双机位启用）。
- **质检拒绝路径改为落 rejected 资产行**：图已上传（现状事实），建 `RenderAsset(status='rejected')` 指向它 + attempt.asset_id 关联，scene 仍 FAILED——"评测/管理端可查全部候选"由此成立，孤儿对象转正为有主候选。被 fenced 时与现语义一致：一律不写库。
- API 面：`_to_render_scene_schema` 加 `include_all_assets: bool = False`——消费端只回 `status='selected'`（现单资产行为等价，无破坏）；`get_admin_render_job`/`list_admin_render_jobs` 传 True 回全量；pydantic `RenderAsset` 加 `status: str`（additive）。

### E. 范围定级

- **rejected 保留期清理任务延后至 OPT3-1**（缺口记录）：Storage Protocol 无 delete，扩展存储层超出本任务；阶段一 rejected 仅来自本地启发式质检、量极小；schema（status + created_at）已备齐，清理任务到 VLM 上量前落地即可。
- seed 透传接口就位但恒 null（供应商现响应无 seed），OPT1-11 能力发现后填充。
- quality_vlm attempt 类型只入枚举不产生行（OPT3-1 接入时零 schema 变更）。

## 涉及文件

- `db/models.py` + Alembic migration（render_attempts 新表 + render_assets.status + render_scenes.selected_asset_id）
- `integrations/ai_render/base.py`（Result 增量）、`openai_images.py`、`ali_multimodal.py`（usage 透传）
- `domains/rendering/pipeline.py`（write-ahead/终态/attempt_no/路径/rejected 资产/selected 回写/model_snapshot 参数）
- `domains/rendering/service.py`（reclaim 收敛 INTERRUPTED；schema 转换 include_all_assets）
- `domains/rendering/schemas.py`（RenderAsset.status）
- `workers/tasks.py`（构建 renderer 时传 model_snapshot）
- 测试：新增 `tests/domains/test_render_attempt.py`；更新 `tests/workers/test_render_pipeline.py`（路径/selected 断言）、`tests/domains/test_scene_retry.py`（reclaim 收敛）、适配器测试（usage 透传）、`tests/api/test_render_job_routes.py`（消费端只回 selected）

## 开发步骤

- [x] 1. migration + 模型三件套；upgrade/downgrade 往返（Postgres 验证）；现有测试不受 server_default 影响。
- [x] 2. AiRenderResult 增量 + 两适配器 usage 透传 + 适配器测试（openai/ali 各 1）。
- [x] 3. pipeline write-ahead + 终态条件更新 + attempt_no 分配 + model_snapshot 参数接线（worker 传真值 via build_model_snapshot、测试传 None）；用例：成功终态全字段（provider_request_id/usage/seed/asset_id/duration）、AiRenderError→FAILED、attempt_no 递增 [1,2]。
- [x] 4. 候选资产：路径加 attempt 维度、成功 selected+回写 selected_asset_id、质检拒绝落 rejected 行（store 后）/无资产（store 前）；用例齐备。
- [x] 5. reclaim 收敛 INTERRUPTED 用例；API 面 include_all_assets（消费端只 selected、admin 全量）服务级用例。
- [x] 6. 全量 786 passed + ruff 干净。
- 实现记录：(a) `build_model_snapshot` 为尽力而为观测元数据——取用失败(模型缺失/瞬时错误/测试 FakeSession)一律降级 None 并 log，绝不中断渲染;两处 FakeSession 测试补 stub。(b) attempt fencing 用 `WHERE status='RUNNING'` 条件更新,与场景层 claim_token fencing 互补,无新 token。(c) 质检拒绝落 rejected 资产同时转正了"现状孤儿存储对象"。(d) selected_asset_id 无 FK(反向成环 + sqlite create_all 限制),应用层维护。

## 验证方式

```sh
cd apps/api && uv run alembic upgrade head && uv run alembic downgrade -1 && uv run alembic upgrade head
cd apps/api && uv run pytest tests/domains/test_render_attempt.py tests/workers/test_render_pipeline.py tests/domains/test_scene_retry.py tests/integrations/ tests/api/test_render_job_routes.py -q
cd apps/api && uv run pytest -q && uv run ruff check .
```

## 评审维度自检（依 2026-07-05 评审维度清单）

- 维度 2（数据模型）：新表唯一约束 `(scene, type, no)`；selected_asset_id 不加 FK 的成环理由记录；render_assets.status server_default 平滑回填；无 FK 的 asset_id 弱引用（attempt 先于 asset 存在，强约束会倒置写序）。✓
- 维度 3（状态机与并发）：write-ahead 独立 commit（调用前崩溃有痕）；终态条件更新 = attempt 层 fencing（与场景层 claim_token fencing 互补，时序闭环已论证）；watchdog 收敛挂在既有 reclaim 事务内。✓
- 维度 5（API 与前端）：消费端只回 selected 与现单资产行为等价（无破坏）；admin 增 status 为 additive；openapi contract 测试实现时验证。✓
- 维度 6（评测与数据）：OPT1-9 数据源就绪——模型版本/参数/种子（预留）/耗时/usage/单价快照逐 attempt 可查；rejected 候选可回看。✓
- 维度 7（阶段依赖）：quality_vlm 枚举预留 OPT3-1；择优逻辑留 OPT3-1/OPT2-7；rejected 清理延后 OPT3-1（Storage 无 delete，缺口记录）；seed 随 OPT1-11 填充。✓
- 维度 8（安全与留存）：禁存密钥由"快照只取非密钥字段"结构性保证；控制图只存 hash（base64 不入 JSON）；prompt 全文可存（S7 允许）；原始留痕与脱敏评测夹具的权限分离随 OPT1-9 落地。✓
- 维度 9（一致性）：与 S7/S10 逐条对齐；两处偏离已记录（payload 语义等价字段集、控制图路径同步加 attempt 维度）；质检拒绝落 rejected 行是对"现状孤儿对象"的转正，与 S10 候选语义一致。✓
- 维度 1/4：不涉计费（attempt 与配额无耦合）；不改外部调用协议（usage 透传是响应侧读取）。N/A
