from datetime import UTC, datetime, timedelta
from time import perf_counter
from uuid import uuid4

from sqlalchemy import select, update

from app.core import redis_lock
from app.core.config import get_settings
from app.core.logging import log_event, trace_context
from app.core.metrics import record_worker_job
from app.core.runtime_config import get_effective_config
from app.core.storage import build_storage
from app.db import models as db_models
from app.db.session import SessionLocal
from app.domains.ai_models.errors import AiModelNotFoundError
from app.domains.ai_models.service import AiModelService
from app.domains.floorplans.service import FloorPlanService
from app.domains.outbox import dispatcher as outbox_dispatcher
from app.domains.quotas.service import QuotaService
from app.domains.rendering import error_codes
from app.domains.rendering import pipeline as _pipeline_module
from app.domains.rendering.attempt_fencing import interrupt_running_attempts
from app.domains.rendering.config_freeze import (
    RENDER_CONFIG_SNAPSHOT_V1,
    filter_secret_like_params,
    resolve_model_entity_by_id,
)
from app.domains.rendering.pipeline import RenderPipeline
from app.domains.rendering.quality import BasicQualityChecker
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
from app.domains.rendering.service import (
    RenderJobService,
    claim_render_done_notification_context,
)
from app.domains.rendering.state_machine import (
    TERMINAL_RENDER_JOB_STATUSES,
    can_transition_render_job,
)
from app.integrations.ai_render.base import (
    AiRenderAdapter,
    AiRenderResult,
    control_canvas_for_image_size,
)
from app.integrations.ai_render.factory import (
    RendererConfigError,
    build_ai_renderer_from_model,
)
from app.integrations.ai_render.provider_guard import guard_ai_renderer
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.factory import LazyKujialeAdapter, build_kujiale_adapter
from app.integrations.wechat.subscribe_message import (
    RenderDoneSubscribeMessage,
    WechatSubscribeMessageClient,
    WechatSubscribeMessageError,
)
from app.workers.celery_app import celery_app
from app.workers.quantity_export_tasks import export_quantity  # noqa: F401


def build_subscribe_message_client(settings) -> WechatSubscribeMessageClient | None:
    if (
        not settings.wechat_subscribe_message_enabled
        or not settings.wechat_subscribe_template_render_done
    ):
        return None

    return WechatSubscribeMessageClient(
        app_id=settings.wechat_app_id,
        app_secret=settings.wechat_app_secret,
    )
def build_quality_checker(settings) -> BasicQualityChecker:
    return BasicQualityChecker(
        blank_min_variance=settings.render_blank_image_min_variance,
        blank_max_single_color_ratio=settings.render_blank_image_max_single_color_ratio,
    )


def build_quality_checker_from_snapshot(quality: dict) -> BasicQualityChecker:
    """A9:按 job 冻结的 quality 阈值重建质检(设计 §4 原则 #10)。

    字段缺失(快照残缺)时各值回退 BasicQualityChecker 代码默认——与冻结写入侧
    (config_freeze.QUALITY_MIN_DIMENSION 等)同源,不在 worker 新造口径。
    """
    return BasicQualityChecker(
        min_width=int(quality.get("min_width", 256)),
        min_height=int(quality.get("min_height", 256)),
        require_public_url=bool(quality.get("require_public_url", True)),
        blank_min_variance=float(quality.get("blank_min_variance", 16.0)),
        blank_max_single_color_ratio=float(
            quality.get("blank_max_single_color_ratio", 0.92)
        ),
    )


def get_render_job(db_session, job_id: str) -> db_models.RenderJob:
    render_job = db_session.get(db_models.RenderJob, job_id)
    if render_job is None:
        raise RuntimeError(f"Render job not found: {job_id}")
    return render_job


def get_render_job_tenant_id(db_session, job_id: str) -> str:
    return get_render_job(db_session, job_id).tenant_id


# renderer 装配的"确定性配置错误"族(第六轮审核 P1):冻结配置/渲染配置失效,
# 重试必然撞上同一结果,worker 统一收敛(场景 input_snapshot_invalid + job
# 终态)而非重抛让 scene/job 悬挂非终态(Celery 无自动重试,重抛 = 消息悬死)。
# 集合只含 RendererConfigError:由工厂/装配函数对"模型不存在/密钥缺失或无法解密/
# 协议端点非法"显式包装抛出。刻意不捕获内置 RuntimeError/ValueError 大类——那会
# 误伤系统配置错误(如 secret_crypto 缺 AI_INTERIOR_CONFIG_ENCRYPTION_KEY 的
# RuntimeError),把基础设施问题当成输入配置错误收敛;基础设施异常保留向外重抛。
_DETERMINISTIC_RENDERER_CONFIG_ERRORS = (RendererConfigError,)


def build_renderer_for_config(
    db_session, tenant_id: str, model_config
) -> AiRenderAdapter:
    renderer = build_ai_renderer_from_model(model_config)
    return guard_ai_renderer(
        renderer,
        tenant_id=tenant_id,
        model_config_id=model_config.id,
        parameters=model_config.parameters_json or {},
    )


def build_tenant_default_renderer(db_session, tenant_id: str) -> AiRenderAdapter:
    try:
        model_config = AiModelService(db_session).get_default_entity(tenant_id=tenant_id)
    except AiModelNotFoundError as error:
        raise RendererConfigError("尚未配置默认 AI 模型") from error
    return build_renderer_for_config(db_session, tenant_id, model_config)


def build_renderer_from_frozen_snapshot(
    db_session, tenant_id: str, snapshot: dict
) -> AiRenderAdapter:
    """A9 冻结优先:按快照的 model.config_id 从 DB 取实体重建 renderer。

    快照决定"用哪个模型/哪些参数"(冻结的 protocol/model/params 回填实体),
    DB 实体只提供密钥(api_key_ciphertext)与端点——运营换默认模型、改模型参数
    均不影响进行中的 job;唯独换密钥影响进行中 job,与换默认模型同属运营显式
    运维动作。实体已删除/租户不匹配 → RuntimeError,主链不静默降级。
    """
    model_snapshot = snapshot.get("model") or {}
    config_id = model_snapshot.get("config_id")
    entity = (
        resolve_model_entity_by_id(db_session, tenant_id, str(config_id))
        if config_id
        else None
    )
    if entity is None:
        # 与无冻结路径"尚未配置默认 AI 模型"同族错误:消费方按配置缺失处理
        raise RendererConfigError("冻结的渲染模型配置已不存在，无法重建渲染器")
    # 冻结值只覆盖构建期视图,绝不能随意外 commit 写回实体——先脱离 session
    db_session.expunge(entity)
    entity.protocol = str(model_snapshot.get("protocol", entity.protocol))
    entity.model_id = str(model_snapshot.get("model", entity.model_id))
    # 回填的是冻结时已过滤的 params;再过滤一道兜底手写/污染快照
    entity.parameters_json = filter_secret_like_params(model_snapshot.get("params"))
    return build_renderer_for_config(db_session, tenant_id, entity)


def build_refiner_from_frozen_snapshot(
    db_session, tenant_id: str, refiner_snapshot: dict
) -> AiRenderAdapter | None:
    """冻结 refiner 快照 → refiner renderer;取不到/构建失败 → None(尽力而为)。

    与运行时 ``build_refiner`` 容错语义一致:精修是增强,配错/模型删除不中断主渲染,
    退化为单模型。密钥同样按快照 config_id 从 DB 实体取(快照绝不含密钥)。
    """
    config_id = refiner_snapshot.get("config_id")
    entity = (
        resolve_model_entity_by_id(db_session, tenant_id, str(config_id))
        if config_id
        else None
    )
    if entity is None:
        log_event("worker.render_job.frozen_refiner_not_found")
        return None
    # 同主链:冻结覆盖仅限构建期视图,先脱离 session 防写回
    db_session.expunge(entity)
    entity.protocol = str(refiner_snapshot.get("protocol", entity.protocol))
    entity.model_id = str(refiner_snapshot.get("model", entity.model_id))
    entity.parameters_json = filter_secret_like_params(refiner_snapshot.get("params"))
    try:
        return build_renderer_for_config(db_session, tenant_id, entity)
    except Exception:
        log_event("worker.render_job.frozen_refiner_build_failed")
        return None


def build_recovery_adapter_from_frozen_snapshot(
    db_session, tenant_id: str, model_snapshot: dict | None, *, role: str
) -> tuple[AiRenderAdapter | None, dict]:
    """阶段 C execute：冻结 repair/backup 模型快照 → 适配器 + 非密钥快照。

    execute 准入校验已保证 repair 模型存在且能力/价格合规；运行时取不到实体或
    构建失败 → (None, {})，pipeline 侧 fail-closed（绝不静默调用未准入供应商）。
    """
    if not isinstance(model_snapshot, dict) or not model_snapshot.get("config_id"):
        return None, {}
    entity = resolve_model_entity_by_id(db_session, tenant_id, str(model_snapshot["config_id"]))
    if entity is None:
        log_event(f"worker.render_job.frozen_{role}_not_found")
        return None, {}
    db_session.expunge(entity)
    entity.protocol = str(model_snapshot.get("protocol", entity.protocol))
    entity.model_id = str(model_snapshot.get("model", entity.model_id))
    entity.parameters_json = filter_secret_like_params(model_snapshot.get("params"))
    try:
        adapter = build_renderer_for_config(db_session, tenant_id, entity)
    except Exception:
        log_event(f"worker.render_job.frozen_{role}_build_failed")
        return None, {}
    return adapter, model_snapshot


def frozen_control_image_size(snapshot: dict, renderer: AiRenderAdapter) -> tuple[int, int]:
    """worker 的控制图尺寸与冻结 size_contract.provider_input 一致(A8 pipeline 同源)。

    快照缺 size_contract(残缺)时回退适配器尺寸推导(与无冻结路径口径一致)。
    """
    raw = (snapshot or {}).get("size_contract")
    if isinstance(raw, dict):
        provider_input = raw.get("provider_input")
        if (
            isinstance(provider_input, (list, tuple))
            and len(provider_input) == 2
            and all(isinstance(dimension, (int, float)) for dimension in provider_input)
        ):
            return int(provider_input[0]), int(provider_input[1])
    return control_canvas_for_image_size(getattr(renderer, "size", None))


def build_refiner(db_session, tenant_id: str, refiner_name: str):
    """OPT4-5 精修模型:按 name 取管理端配置的模型,构造 refiner renderer + 非密钥快照。

    取不到/构造失败 → (None, None):精修是增强,配错不应中断主渲染(退化为单模型)。
    """
    if not refiner_name.strip():
        return None, None
    try:
        entity = AiModelService(db_session).get_entity_by_name(
            tenant_id=tenant_id, name=refiner_name.strip()
        )
    except AiModelNotFoundError:
        log_event("worker.render_job.refiner_not_found", refiner_name=refiner_name)
        return None, None
    try:
        renderer = guard_ai_renderer(
            build_ai_renderer_from_model(entity),
            tenant_id=tenant_id,
            model_config_id=entity.id,
            parameters=entity.parameters_json or {},
        )
    except Exception:
        log_event("worker.render_job.refiner_build_failed", refiner_name=refiner_name)
        return None, None
    params = entity.parameters_json or {}
    snapshot = {
        "protocol": entity.protocol,
        "model": entity.model_id,
        "params": params,
        "unit_price": params.get("unit_price"),
    }
    return renderer, snapshot


def build_model_snapshot(db_session, tenant_id: str) -> dict | None:
    """默认模型的非密钥快照(OPT1-13),写入 RenderAttempt 留痕。取不到则 None。

    只复制 protocol/model/params/unit_price——绝不含 api_key_ciphertext(禁存密钥)。
    快照是尽力而为的观测元数据:取用失败(模型缺失/瞬时错误)一律降级为 None,
    绝不因元数据获取失败中断渲染。
    """
    try:
        cfg = AiModelService(db_session).get_default_entity(tenant_id=tenant_id)
        params = cfg.parameters_json or {}
        return {
            "protocol": cfg.protocol,
            "model": cfg.model_id,
            "params": params,
            "unit_price": params.get("unit_price"),
        }
    except Exception:
        log_event("worker.render_job.model_snapshot_unavailable", render_job_tenant=tenant_id)
        return None


def renew_render_scene_execution(
    *,
    job_id: str,
    scene_id: str,
    claim_token: str,
    lock_token: str,
    lease_seconds: int,
    active_session=None,
) -> bool:
    """以独立事务续租场景、job 活跃时间和 Redis 锁。

    DB claim token 是正确性边界；仅当场景和 job 仍属于当前执行者时才续 Redis。
    active_session 仅供测试中 SessionLocal 被替换为同一 session 时避免误关闭。
    """
    heartbeat_session = SessionLocal()
    owns_session = heartbeat_session is not active_session
    now = datetime.now(UTC)
    try:
        scene_result = heartbeat_session.execute(
            update(db_models.RenderScene)
            .where(
                db_models.RenderScene.id == scene_id,
                db_models.RenderScene.status == RenderSceneStatus.RENDERING.value,
                db_models.RenderScene.claim_token == claim_token,
            )
            .values(
                heartbeat_at=now,
                lease_expires_at=now + timedelta(seconds=lease_seconds),
            )
        )
        job_result = heartbeat_session.execute(
            update(db_models.RenderJob)
            .where(
                db_models.RenderJob.id == job_id,
                db_models.RenderJob.status == RenderJobStatus.RENDERING.value,
            )
            .values(updated_at=now)
        )
        if scene_result.rowcount != 1 or job_result.rowcount != 1:
            heartbeat_session.rollback()
            return False
        heartbeat_session.commit()
    except Exception as error:  # noqa: BLE001 — pipeline 由 fencing 兜底
        heartbeat_session.rollback()
        log_event(
            "worker.render_job.heartbeat_failed",
            render_job_id=job_id,
            render_scene_id=scene_id,
            error_code=error.__class__.__name__,
        )
        return False
    finally:
        if owns_session:
            heartbeat_session.close()

    if not redis_lock.renew(job_id, lock_token, lease_seconds):
        # Redis 锁只是减少双 worker 空转的优化；DB 租约已成功续约时仍返回 True，
        # 避免把缓存故障误报成 claim token 丢失。
        log_event(
            "worker.render_job.redis_lock_renew_failed",
            render_job_id=job_id,
            render_scene_id=scene_id,
        )
    return True


@celery_app.task(queue="render")
def process_render_job(job_id: str) -> None:
    # acks_late 保持关闭(默认):worker 崩溃后的恢复靠 scene lease + watchdog + claim token
    # fencing(OPT1-5),而非消息重投——重投会与 lease 恢复叠加,反而制造双跑窗口。
    _run_render_job_pipeline(job_id=job_id, settings=get_settings())


class _InvalidSnapshotSentinelRenderer:
    """worker 侧直出终结(不进 pipeline)时占位用的哨兵 renderer。

    只用于 _converge_invalid_snapshot_scenes 构造的终结辅助 pipeline(复用其
    claim/finalize 写法语义)——它**从设计上说不会被调用**:非法快照/冻结模型
    缺失在 worker 装配期短路,运行时/冻结 renderer 都不构建,辅助 pipeline
    也不进 run();万一未来改动让它到达 render_scene,显式爆炸(calls 计数
    供 worker 装配与测试断言"供应商零调用")。
    """

    protocol = "invalid_snapshot_sentinel"

    def __init__(self) -> None:
        # 供应商调用计数:worker 装配 + 测试断言共用(恒为 0,被调用即破洞)
        self.calls = 0

    def render_scene(self, request) -> AiRenderResult:
        self.calls += 1
        raise RuntimeError(
            "非法冻结快照必须硬失败,worker 装配破洞:哨兵 renderer 被调用 "
            f"(scene_id={getattr(request, 'scene_id', None)})"
        )


def _advance_path(
    current: RenderJobStatus, target: RenderJobStatus
) -> list[RenderJobStatus]:
    """沿状态机合法边从 current 步进到 target 的中间状态序列(不含 current,
    含 target);不可达返回空列表。与 pipeline._advance_to_rendering 的推进
    序列同源(CREATED→PLAN_RESOLVED→STRUCTURE_READY→QUEUED→RENDERING)。
    """
    path: list[RenderJobStatus] = []
    cursor = current
    while cursor != target:
        advanced = next(
            (
                candidate
                for candidate in RenderJobStatus
                if candidate not in TERMINAL_RENDER_JOB_STATUSES
                and candidate not in path
                and candidate != cursor
                and can_transition_render_job(cursor, candidate)
            ),
            None,
        )
        if advanced is None:
            return []
        path.append(advanced)
        cursor = advanced
    return path


def _converge_invalid_snapshot_scenes(
    db_session, job_id: str, *, tenant_id: str, failure_reason: str
) -> None:
    """快照失效(非法外形/版本,或冻结模型已删)的 worker 侧确定性硬失败。

    不构建任何 renderer、不进 pipeline,直接把能真实 claim 的场景终结为
    ``input_snapshot_invalid``(failure_origin=system,与 pipeline 内
    SceneSpec/size_contract 硬失败分支同码),并在没有活跃 RENDERING 场景时
    把 job 落到终态:

    - 场景终结经 ``RenderPipeline._claim_scene/_finalize_scene_failed`` 同一
      条路径(原子 UPDATE 带 claim fencing + 心跳,释放租约),不在 worker
      新造写法语义;
    - 快照失效意味着冻结配置整体不可信——跳过 SceneSpec 逐场景读取,不与
      pipeline 分场景处理重复;
    - RENDERING 场景按租约分两类(第五轮审核 P2):租约已过期(崩溃/失联
      执行者留下)→ 可安全抢占,原子 UPDATE 夺过租约后照常终结,**并同步
      把遗留 RUNNING RenderAttempt 收敛为 INTERRUPTED**(第六轮审核 P1,
      与 watchdog 同语义,共用 attempt_fencing.interrupt_running_attempts)
      ——否则慢返回的旧 worker 的终结更新只查 status='RUNNING',会把
      attempt 写成 SUCCEEDED,形成"FAILED scene + SUCCEEDED attempt";
      租约仍活跃(滚动部署下旧 worker 未退出、正在渲染)→ **绝不强行终结**
      (那会绕过 fencing 与旧 worker 双写),保留原样,且**job 不落终态**
      ——终态 job 的悬挂场景经 watchdog 回收重入队后会撞上
      ``run() 的终态早退`` 永远卡住,故等活跃场景自行收尾(其 fencing
      失效由 watchdog 处理)后,下一次收敛/入队再把 job 落终态;
    - job 汇总幂等(第六轮审核 P2):只要不存在活跃场景(无 PENDING、无
      活跃 RENDERING),就按 DB 中**全部** scene 状态汇总终态(与
      pipeline._summarize_job 同判定:全 FAILED→FAILED、有 SUCCEEDED→
      PARTIAL_READY),与本次新终结几个无关——上次执行若在 scene 终结
      提交后、job 汇总前退出,重入时能修复"scene 已终态、job 悬挂"。
    - job 只在仍处于非终态时落 FAILED/PARTIAL_READY(带条件 UPDATE):已在
      终态(如过期)不覆写;有场景已成功则落 PARTIAL_READY(显式重置重跑
      仍会撞上同一硬失败,不会产生"一半新模型一半旧模型"的混跑)。

    安全网:pipeline 侧对同一快照独立 fail-closed(_size_contract_for_job
    校验 version),即使其他入口直构 pipeline 也硬失败,不依赖本函数先行。
    """
    job = db_session.get(db_models.RenderJob, job_id)
    if job is None:
        raise RuntimeError(f"Render job not found: {job_id}")
    scenes = db_session.scalars(
        select(db_models.RenderScene)
        .where(db_models.RenderScene.render_job_id == job_id)
        .order_by(db_models.RenderScene.room_type)
    ).all()
    # 从定义模块取类:worker 装配测试会把本模块的 RenderPipeline 替换为
    # 装配记录桩(RenderPipeline 类替换是 worker 测试的既定隔离方式),
    # 场景终结必须拿到真实类的 claim/fencing/finalize 语义
    helper = _pipeline_module.RenderPipeline(
        db_session=db_session,
        renderer=_InvalidSnapshotSentinelRenderer(),  # 必不被调用,见类注释
    )
    now = datetime.now(UTC)
    finalized = 0
    has_active_rendering_scene = False
    for scene in scenes:
        status = RenderSceneStatus(scene.status)
        if status in {RenderSceneStatus.SUCCEEDED, RenderSceneStatus.FAILED}:
            continue
        if status == RenderSceneStatus.RENDERING:
            lease_expires_at = scene.lease_expires_at
            lease_expired = lease_expires_at is not None and (
                lease_expires_at.replace(tzinfo=UTC)
                if lease_expires_at.tzinfo is None
                else lease_expires_at
            ) <= now
            if not lease_expired:
                # 租约仍活跃(含未写租约):属于存活执行者,fencing 不允许抢占;
                # 跳过该场景,并阻止 job 落终态(其收尾/回收路径会自行收敛)
                has_active_rendering_scene = True
                continue
            # 过期租约可安全抢占:旧执行者已失联,原子 UPDATE 夺过租约再走
            # 正常 _finalize_scene_failed(带 claim fencing)终结——与
            # _claim_scene(PENDING→RENDERING)同语义,只是起点是过期 RENDERING
            token = str(uuid4())
            preempted = db_session.execute(
                update(db_models.RenderScene)
                .where(
                    db_models.RenderScene.id == scene.id,
                    db_models.RenderScene.status == RenderSceneStatus.RENDERING.value,
                    db_models.RenderScene.lease_expires_at <= now,
                )
                .values(
                    claim_token=token,
                    claimed_at=now,
                    heartbeat_at=now,
                    lease_expires_at=now + timedelta(seconds=helper.scene_lease_seconds),
                )
            )
            # 抢占成功即换主:失联执行者遗留的 RUNNING attempt 必须在**同一事务**
            # 收敛为 INTERRUPTED(attempt 层 fencing,与 watchdog 回收同一实现)——
            # 若在 commit 后才 fencing,旧 worker 可在窗口内把 RUNNING attempt 写成
            # SUCCEEDED,fencing 只匹配 RUNNING 无法再纠正,形成"FAILED scene +
            # SUCCEEDED attempt"。先 fencing 再 commit,原子生效后慢返回的旧 worker
            # 终结更新 WHERE status='RUNNING' 自然 no-op。
            if preempted.rowcount == 1:
                interrupt_running_attempts(db_session, scene.id, now=now)
            db_session.commit()
            if preempted.rowcount != 1:
                # 租约在判断后被续约/已被他人接管 → 视为活跃,不抢占、不终结
                has_active_rendering_scene = True
                continue
        else:  # PENDING:经 pipeline 的正常 claim 路径抢占(同一写法语义)
            token = str(uuid4())
            if not helper._claim_scene(scene, token):
                # 未抢到(并发者抢先转 RENDERING/已终结)→ 不覆写;若已被
                # 他人抢占渲染,同样阻止 job 落终态(下轮收敛再判)
                db_session.refresh(scene)
                if RenderSceneStatus(scene.status) == RenderSceneStatus.RENDERING:
                    has_active_rendering_scene = True
                continue
        helper._finalize_scene_failed(
            scene,
            token,
            failure_reason,
            failure_code=error_codes.INPUT_SNAPSHOT_INVALID,
            failure_origin="system",
        )
        finalized += 1
    db_session.commit()
    if has_active_rendering_scene:
        # 仍有存活执行者持有的场景:job 保持非终态,等其收尾(成功则下轮
        # 收敛得 PARTIAL_READY;失联则 watchdog 回收重置 PENDING 并重入队,
        # 重入的 worker 会再次走到这里把所有场景终结后落终态)
        log_event(
            "worker.render_job.invalid_snapshot_deferred",
            render_job_id=job_id,
            render_job_tenant=tenant_id,
            finalized_scene_count=finalized,
        )
        return
    # 幂等汇总(第六轮审核 P2):不再依赖本次 finalized 数量。上次执行若在
    # scene 终结提交后、job 汇总前退出,本次 finalized==0——仍按 DB 中全部
    # scene 状态汇总,修复"scene 已终态、job 悬挂非终态"。
    db_session.refresh(job)
    current_status = RenderJobStatus(job.status)
    if current_status in TERMINAL_RENDER_JOB_STATUSES:
        return
    # 无活跃场景时 scene 只能处于 PENDING(claim 失败,非租约 RENDERING)或终态;
    # 全部终态 → 汇总落终态,仍有 PENDING → 保持非终态等下轮收敛。
    scene_statuses = [RenderSceneStatus(scene.status) for scene in scenes]
    if RenderSceneStatus.PENDING in scene_statuses:
        log_event(
            "worker.render_job.invalid_snapshot_pending_remains",
            render_job_id=job_id,
            render_job_tenant=tenant_id,
            finalized_scene_count=finalized,
        )
        return
    # 终态判定与 pipeline._summarize_job 同口径:全 FAILED→FAILED,
    # 有 SUCCEEDED 且有 FAILED→PARTIAL_READY,全 SUCCEEDED(failed_count==0)
    # →SUCCEEDED(不能因收敛把本已全成功的 job 降成 PARTIAL_READY)。
    failed_count = sum(
        status == RenderSceneStatus.FAILED for status in scene_statuses
    )
    any_succeeded = RenderSceneStatus.SUCCEEDED in scene_statuses
    if failed_count == 0 and any_succeeded:
        target_status = RenderJobStatus.SUCCEEDED
    elif any_succeeded:
        target_status = RenderJobStatus.PARTIAL_READY
    else:
        target_status = RenderJobStatus.FAILED
    # 状态机只允许 RENDERING/PARTIAL_READY → FAILED/PARTIAL_READY:从更早的
    # 阶段(QUEUED 等)先步进到 RENDERING 再落终态(与 pipeline.run 的推进
    # 序列同路径,逐步经状态机校验)
    now = datetime.now(UTC)
    for intermediate in _advance_path(current_status, RenderJobStatus.RENDERING):
        stepped = db_session.execute(
            update(db_models.RenderJob)
            .where(
                db_models.RenderJob.id == job_id,
                db_models.RenderJob.status == current_status.value,
            )
            .values(status=intermediate.value, updated_at=now)
        )
        if stepped.rowcount != 1:
            # 并发执行者已改动状态(含落终态)→ 不再覆写
            db_session.rollback()
            log_event(
                "worker.render_job.invalid_snapshot_status_race",
                render_job_id=job_id,
                render_job_tenant=tenant_id,
            )
            return
        current_status = intermediate
    result = db_session.execute(
        update(db_models.RenderJob)
        .where(
            db_models.RenderJob.id == job_id,
            db_models.RenderJob.status.notin_(
                [status.value for status in TERMINAL_RENDER_JOB_STATUSES]
            ),
        )
        .values(
            status=target_status.value,
            # 全成功(SUCCEEDED)清空失败摘要,与 pipeline._summarize_job 成功路径
            # (failure_summary=None)同口径;否则按实际失败数写汇总。
            failure_summary=(
                None
                if target_status == RenderJobStatus.SUCCEEDED
                else f"{failed_count} 个场景渲染失败"
            ),
            updated_at=now,
        )
    )
    db_session.commit()
    log_event(
        "worker.render_job.invalid_snapshot_failed",
        render_job_id=job_id,
        render_job_tenant=tenant_id,
        finalized_scene_count=finalized,
        render_job_status=target_status.value if result.rowcount == 1 else "unchanged",
    )


def _usable_frozen_renderer_config(snapshot: object) -> dict | None:
    """worker 装配的冻结快照外形守卫(A-fix3 #2;第四轮审核 P1 改三态)。

    三态语义,与 pipeline 的 fail-closed 边界严格一致:

    - ``None``(NULL,无冻结旧数据)→ 返回 None,调用方回退运行时装配
      (合法常态,不记事件);
    - dict 且 version 支持 → 返回快照,走冻结装配;
    - **非 dict 或 version 不支持 → 返回 {}("invalid" 标记),调用方绝不
      回退运行时装配**:worker 不经 pipeline 直接把场景终结为
      ``input_snapshot_invalid``(见 _converge_invalid_snapshot_scenes)
      ——worker 不按旧版本重建 renderer,pipeline 对同一快照也独立判定
      version 非 v1 → size_contract 不可用硬失败,两侧共用同一边界,杜绝
      "worker 回退当前默认模型渲染、pipeline 却消费旧快照字段"的混用。
    """
    if snapshot is None:
        return None
    if not isinstance(snapshot, dict):
        log_event(
            "worker.render_job.frozen_snapshot_invalid_shape",
            snapshot_type=snapshot.__class__.__name__,
        )
        return {}
    version = snapshot.get("version")
    if version != RENDER_CONFIG_SNAPSHOT_V1:
        log_event(
            "worker.render_job.frozen_snapshot_unsupported_version",
            snapshot_version=version,
        )
        return {}
    return snapshot


def _run_render_job_pipeline(job_id: str, settings) -> None:
    lock_token = str(uuid4())
    lock_ttl = settings.render_scene_lease_seconds
    # per-job 锁是尽力而为的优化(避免双 worker 空转);正确性由 pipeline 场景原子抢占保证。
    if not redis_lock.acquire(job_id, lock_token, lock_ttl):
        log_event("worker.render_job.locked_skip", render_job_id=job_id)
        return

    db_session = SessionLocal()
    started_at = perf_counter()
    renderer: AiRenderAdapter | None = None
    refiner: AiRenderAdapter | None = None
    with trace_context(f"worker-{job_id}"):
        try:
            log_event("worker.render_job.start", render_job_id=job_id)
            render_job = get_render_job(db_session, job_id)
            tenant_id = render_job.tenant_id
            # A9 冻结优先(设计 §4 原则 #10),三态分支:
            # - job 带合法冻结配置 → renderer/链路风格/render_mode/quality/
            #   control_image_size 全部取冻结值;
            # - 快照为 None(NULL,旧数据)→ 回退运行时取数,行为与现状一致;
            # - 快照非 NULL 但非法(非 dict/版本不支持,见
            #   _usable_frozen_renderer_config)→ 绝不回退运行时:worker 直出
            #   场景终结,不经 pipeline——场景/job 终结语义(claim/fencing/
            #   input_snapshot_invalid/FAILED 终态)与 pipeline 的
            #   SceneSpec/size_contract 硬失败分支同源,见
            #   _converge_invalid_snapshot_scenes;pipeline 侧对同一
            #   快照独立 fail-closed(version 非 v1 → size_contract 不可用)兜底。
            frozen_snapshot = _usable_frozen_renderer_config(
                render_job.renderer_config_snapshot_json
            )
            if frozen_snapshot is not None and not frozen_snapshot:
                _converge_invalid_snapshot_scenes(
                    db_session,
                    job_id,
                    tenant_id=tenant_id,
                    failure_reason=(
                        "input_snapshot_invalid: 冻结 renderer_config 快照外形非法"
                        "或版本不受支持"
                    ),
                )
                return
            if frozen_snapshot is None:
                try:
                    renderer = build_tenant_default_renderer(db_session, tenant_id)
                except _DETERMINISTIC_RENDERER_CONFIG_ERRORS as error:
                    # 运行时默认模型未配置/已删、密钥被清除、协议端点非法:
                    # 与冻结模型缺失同族——渲染前置配置确定性失效,收敛(场景
                    # input_snapshot_invalid + job 终态)而非向外重抛让 job
                    # 悬停非终态(Celery 无自动重试);基础设施异常不在集合内,重抛。
                    log_event(
                        "worker.render_job.runtime_renderer_unavailable",
                        render_job_id=job_id,
                        render_job_tenant=tenant_id,
                        error_code=error.__class__.__name__,
                    )
                    _converge_invalid_snapshot_scenes(
                        db_session,
                        job_id,
                        tenant_id=tenant_id,
                        failure_reason=f"input_snapshot_invalid: {error}",
                    )
                    return
                effective = get_effective_config(db_session, tenant_id)
                model_snapshot = build_model_snapshot(db_session, tenant_id) or {}
                # OPT4-5 双模型串联:配了精修模型则两跳,否则单模型(现状)
                refiner, refiner_snapshot = build_refiner(
                    db_session, tenant_id, effective.render_refiner_model_name
                )
                control_map_style = effective.render_control_map_style
                furniture_control_style = effective.render_furniture_control_style
                # 渲染模式随默认模型的 parameters_json 配置(OPT1-11),取不到回退 reference
                render_mode = str(
                    model_snapshot.get("params", {}).get("render_mode", "reference")
                )
                quality_checker = build_quality_checker(settings)
                # 适配器的 size 同源于模型配置 image_size;取不到(如测试 Fake)回退方图
                control_image_size = control_canvas_for_image_size(
                    getattr(renderer, "size", None)
                )
            # 阶段 C execute 适配器默认空（无冻结快照回退路径或未配置 repair/backup
            # 模型时）；仅冻结分支按快照装配，缺失即 None，pipeline fail-closed。
            repairer = None
            repairer_snapshot: dict = {}
            backup_renderer = None
            backup_snapshot: dict = {}
            if frozen_snapshot is not None:
                try:
                    renderer = build_renderer_from_frozen_snapshot(
                        db_session, tenant_id, frozen_snapshot
                    )
                except _DETERMINISTIC_RENDERER_CONFIG_ERRORS as error:
                    # 冻结配置确定性失效(第六轮审核 P1):冻结模型已删/config_id 缺失、
                    # 运营清除密钥或密钥无法解密、非法协议/端点——统一由工厂/装配函数
                    # 包装为 RendererConfigError。本质是快照失效,确定性收敛(场景
                    # input_snapshot_invalid + job 终态)而非向外重抛让 job 悬停非终态
                    # (Celery 无自动重试,重抛 = 消息异常悬死);基础设施异常(DB/存储/
                    # 意外 bug)不在集合内,保留重抛。
                    log_event(
                        "worker.render_job.frozen_renderer_rebuild_failed",
                        render_job_id=job_id,
                        render_job_tenant=tenant_id,
                        error_code=error.__class__.__name__,
                    )
                    _converge_invalid_snapshot_scenes(
                        db_session,
                        job_id,
                        tenant_id=tenant_id,
                        failure_reason=f"input_snapshot_invalid: {error}",
                    )
                    return
                model_snapshot = frozen_snapshot.get("model") or {}
                control_map_style = frozen_snapshot.get("control_map_style", "lineart")
                furniture_control_style = frozen_snapshot.get(
                    "furniture_control_style", "none"
                )
                render_mode = str(frozen_snapshot.get("render_mode", "reference"))
                quality_checker = build_quality_checker_from_snapshot(
                    frozen_snapshot.get("quality") or {}
                )
                frozen_refiner_snapshot = frozen_snapshot.get("refiner")
                if isinstance(frozen_refiner_snapshot, dict):
                    refiner = build_refiner_from_frozen_snapshot(
                        db_session, tenant_id, frozen_refiner_snapshot
                    )
                    refiner_snapshot = (
                        frozen_refiner_snapshot if refiner is not None else {}
                    )
                else:
                    refiner = None
                    refiner_snapshot = {}
                control_image_size = frozen_control_image_size(
                    frozen_snapshot, renderer
                )
                # 阶段 C execute：按冻结快照装配 repair/backup 适配器（准入校验保证
                # 配置；构建失败 → None，pipeline fail-closed 不静默调用）。
                repairer, repairer_snapshot = build_recovery_adapter_from_frozen_snapshot(
                    db_session, tenant_id, frozen_snapshot.get("repair_model"), role="repair"
                )
                backup_renderer, backup_snapshot = build_recovery_adapter_from_frozen_snapshot(
                    db_session, tenant_id, frozen_snapshot.get("backup_model"), role="backup"
                )
            RenderPipeline(
                db_session=db_session,
                renderer=renderer,
                storage=build_storage(settings),
                quality_checker=quality_checker,
                control_image_size=control_image_size,
                scene_lease_seconds=settings.render_scene_lease_seconds,
                # 每完成一个场景续租 per-job 锁,使多场景 job 全程持锁
                on_scene_progress=lambda: redis_lock.renew(job_id, lock_token, lock_ttl),
                on_scene_heartbeat=lambda scene_id, claim_token: (
                    renew_render_scene_execution(
                        job_id=job_id,
                        scene_id=scene_id,
                        claim_token=claim_token,
                        lock_token=lock_token,
                        lease_seconds=lock_ttl,
                        active_session=db_session,
                    )
                ),
                model_snapshot=model_snapshot,
                control_map_style=control_map_style,
                furniture_control_style=furniture_control_style,
                render_mode=render_mode,
                refiner=refiner,
                refiner_snapshot=refiner_snapshot,
                repairer=repairer,
                repairer_snapshot=repairer_snapshot,
                backup_renderer=backup_renderer,
                backup_snapshot=backup_snapshot,
            ).run(job_id)
            cfg = get_effective_config(db_session, tenant_id)
            subscribe_client = build_subscribe_message_client(cfg)
            notification_context = (
                claim_render_done_notification_context(db_session, job_id)
                if subscribe_client is not None
                else None
            )
            if notification_context is not None:
                try:
                    subscribe_client.send_render_done(
                        RenderDoneSubscribeMessage(
                            completed_scene_count=(
                                notification_context.completed_scene_count
                            ),
                            openid=notification_context.openid,
                            page="/pages/plan-search/index",
                            status=notification_context.status,
                            template_id=cfg.wechat_subscribe_template_render_done,
                        )
                    )
                except WechatSubscribeMessageError as error:
                    log_event(
                        "worker.render_job.subscribe_message_failed",
                        render_job_id=job_id,
                        error_code=error.__class__.__name__,
                    )
            record_worker_job("succeeded")
            log_event(
                "worker.render_job.finish",
                render_job_id=job_id,
                duration_ms=int((perf_counter() - started_at) * 1000),
            )
        except Exception as error:
            record_worker_job("failed")
            log_event(
                "worker.render_job.failed",
                render_job_id=job_id,
                duration_ms=int((perf_counter() - started_at) * 1000),
                error_code=error.__class__.__name__,
            )
            raise
        finally:
            try:
                for active_renderer in (renderer, refiner):
                    close_renderer = getattr(active_renderer, "close", None)
                    if callable(close_renderer):
                        close_renderer()
            finally:
                redis_lock.release(job_id, lock_token)
                db_session.close()


@celery_app.task(queue="default")
def expire_stale_render_jobs() -> int:
    db_session = SessionLocal()
    cfg = get_effective_config(db_session)
    try:
        service = RenderJobService(
            db_session=db_session,
            floorplan_service=FloorPlanService(
                db_session=db_session,
                # expire/reclaim 不建快照、不触 adapter;懒构建使 kujiale 错配不炸 beat。
                adapter=LazyKujialeAdapter(lambda: build_kujiale_adapter(cfg)),
                cache=KujialeCache(db_session),
            ),
            quota_service=QuotaService(
                db_session=db_session,
                daily_limit=cfg.daily_free_quota,
            ),
            queue=CeleryRenderJobQueue(),
        )
        # 先回收崩溃卡住的场景(重置 PENDING + 重入队),再过期真正无进展的 job(OPT1-5)
        reclaimed_count = service.reclaim_expired_scene_leases(
            now=datetime.now(UTC),
            grace_seconds=cfg.render_scene_lease_grace_seconds,
        )
        expired_count = service.expire_stale_jobs(
            now=datetime.now(UTC),
            expire_after_minutes=cfg.render_job_expire_after_minutes,
        )
        log_event(
            "worker.render_job.expire_stale",
            expired_count=expired_count,
            reclaimed_count=reclaimed_count,
        )
        return expired_count
    finally:
        db_session.close()


@celery_app.task(queue="default")
def dispatch_outbox_events() -> int:
    db_session = SessionLocal()
    cfg = get_effective_config(db_session)
    try:
        from app.domains.outbox.dispatcher import dispatch_pending

        now = datetime.now(UTC)
        return dispatch_pending(
            db_session,
            now,
            max_attempts=cfg.outbox_max_attempts,
        )
    finally:
        db_session.close()


outbox_dispatcher.register(
    "render.job.enqueue",
    lambda payload: process_render_job.delay(payload["job_id"]),
)
class CeleryRenderJobQueue:
    def enqueue_render_job(self, job_id: str) -> None:
        process_render_job.delay(job_id)
