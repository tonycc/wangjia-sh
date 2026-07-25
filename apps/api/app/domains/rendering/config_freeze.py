"""渲染配置冻结:创建任务时把链路/模型/质量/尺寸配置落成不可变快照(阶段 A / Task A7)。

设计 §4 原则 #10「配置变更只影响新任务」:运营中途调整 control_map_style、质量阈值
或切换默认模型,不得影响已排队/进行中的任务。因此 create_render_job 在建单时把
worker 运行时同源的配置(get_effective_config + 租户默认模型实体)冻结进
``RenderJob.renderer_config_snapshot_json``;worker 装配(A9)优先读冻结值,
无冻结(旧数据)才回退运行时取数。

安全约束:快照只含非密钥字段(protocol/model_id/params/unit_price + 定位 DB 实体的
config_id)——绝不复制 ``api_key_ciphertext`` 或任何密钥材料,落库列对运营/评测可见。
params 进快照前经键级过滤(``filter_secret_like_params``),防运营误在 parameters_json
夹带密钥落库。worker 用冻结快照重建 renderer 时,按 ``config_id`` 从 DB 取实体拿
密钥(``resolve_model_entity_by_id``),快照决定"用哪个模型/哪些参数",DB 提供密钥。

本模块独立于 service/worker 两侧:service 在建单事务内调用,worker 装配(A9)复用
同一份构造/读取函数,避免两边各写一份导致冻结口径漂移。
"""

from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import log_event
from app.core.runtime_config import get_effective_config
from app.domains.ai_models.errors import AiModelNotFoundError
from app.domains.ai_models.models import AiModelConfig
from app.domains.ai_models.service import AiModelService
from app.domains.rendering.size_contract import build_size_contract

# 冻结快照整体结构版本:字段增删/语义变化时递增,旧任务凭 version 回放解释。
RENDER_CONFIG_SNAPSHOT_V1 = "render-config-v1"

# 质量配置版本:BasicQualityChecker 阈值口径演进时递增,与 settings 取值无关。
QUALITY_CONFIG_V1 = "quality-v1"

# 质量阈值的代码默认(min_width/min_height/require_public_url 目前无 settings 入口,
# 与 BasicQualityChecker 构造默认值保持一致;演进时连同 config_version 一起升)。
QUALITY_MIN_DIMENSION = 256

# params 键级过滤(A7 评审遗留):运营可自由编辑模型 parameters_json,其中若夹带
# 疑似密钥键会随快照明文落库——按键名子串(大小写不敏感)剔除,宁宽勿漏。
_SECRET_LIKE_KEY_PARTS = ("key", "secret", "token", "password")


def filter_secret_like_params(params: dict[str, Any] | None) -> dict[str, Any]:
    """剔除疑似密钥键(*key*/secret/token/password,大小写不敏感)后的 params 副本。

    只按键名过滤、不改值;不含疑似键时原样返回副本。嵌套 dict 不再下钻——快照
    只承诺顶层键不泄密,嵌套结构由同样的调用方纪律约束(extra_parameters 走
    编辑参数自由通道,语义上非密钥,见 factory.build_ai_renderer_from_model)。
    """
    if not params:
        return {}
    return {
        key: value
        for key, value in params.items()
        if not any(part in str(key).lower() for part in _SECRET_LIKE_KEY_PARTS)
    }


def model_snapshot_from_entity(entity: AiModelConfig) -> dict[str, Any]:
    """从模型实体提取非密钥快照(config_id/protocol/model/params/unit_price)。

    只复制白名单字段——``api_key_ciphertext`` 永不进入快照;params 先经
    ``filter_secret_like_params`` 键级过滤。``config_id``(实体主键)供 worker
    按冻结身份从 DB 回取实体拿密钥重建 renderer,本身非密钥材料。
    """
    params = filter_secret_like_params(entity.parameters_json)
    return {
        "config_id": entity.id,
        "protocol": entity.protocol,
        "model": entity.model_id,
        "params": params,
        "unit_price": params.get("unit_price"),
    }


def resolve_model_entity_by_id(
    db_session: Session, tenant_id: str, config_id: str
) -> AiModelConfig | None:
    """按冻结快照的 config_id 取 DB 模型实体(worker 重建 renderer 取密钥用)。

    租户隔离:实体必须属于 job 的 tenant——快照被污染/跨租户引用时取不到,
    调用方按"模型已删除"同语义处理,绝不跨租户借用密钥。
    """
    return AiModelService(db_session).get_entity_by_id_or_none(
        tenant_id=tenant_id, model_id=config_id
    )


def build_quality_config_snapshot(settings: Settings) -> dict[str, Any]:
    """创建时刻的质量阈值快照,带 config_version 供旧任务回放解释。"""
    return {
        "config_version": QUALITY_CONFIG_V1,
        "blank_min_variance": settings.render_blank_image_min_variance,
        "blank_max_single_color_ratio": settings.render_blank_image_max_single_color_ratio,
        "min_width": QUALITY_MIN_DIMENSION,
        "min_height": QUALITY_MIN_DIMENSION,
        "require_public_url": True,
    }


def build_refiner_config_snapshot(
    db_session: Session,
    tenant_id: str,
    refiner_name: str,
) -> dict[str, Any] | None:
    """精修模型的非密钥快照;未配置/取不到 → None(与 worker 同为尽力而为的降级)。

    精修是增强而非主链:配置名写错不应阻断建单,降级为单模型冻结,与
    worker ``build_refiner`` 的容错语义保持一致。
    """
    if not refiner_name.strip():
        return None
    try:
        entity = AiModelService(db_session).get_entity_by_name(
            tenant_id=tenant_id, name=refiner_name.strip()
        )
    except AiModelNotFoundError:
        log_event(
            "render.job.refiner_snapshot_not_found",
            render_job_tenant=tenant_id,
            refiner_name=refiner_name,
        )
        return None
    return model_snapshot_from_entity(entity)


def build_renderer_config_snapshot(db_session: Session, tenant_id: str) -> dict[str, Any]:
    """构建 create_render_job 落库的完整冻结快照(数据源与 worker 运行时同源)。

    - effective 配置(get_effective_config):control/furniture 控制图风格、精修模型名;
    - 租户默认模型实体:非密钥快照、render_mode、image_size → 尺寸契约;
    - quality:同一 effective Settings 的质量阈值 + config_version。

    调用方须已保证默认模型存在(service 的 ``_require_default_ai_model`` 先挡),
    本函数不再引入新的失败路径。
    """
    effective = get_effective_config(db_session, tenant_id)
    default_model = AiModelService(db_session).get_default_entity(tenant_id=tenant_id)
    model_snapshot = model_snapshot_from_entity(default_model)
    params = filter_secret_like_params(default_model.parameters_json)
    # 渲染模式随默认模型 parameters_json 配置(OPT1-11),取不到回退 reference——
    # 与 worker 装配时的回退口径一致。
    render_mode = str(params.get("render_mode", "reference"))
    return {
        "version": RENDER_CONFIG_SNAPSHOT_V1,
        "control_map_style": effective.render_control_map_style,
        "furniture_control_style": effective.render_furniture_control_style,
        "render_mode": render_mode,
        "model": model_snapshot,
        "refiner": build_refiner_config_snapshot(
            db_session, tenant_id, effective.render_refiner_model_name
        ),
        "quality": build_quality_config_snapshot(effective),
        "size_contract": build_size_contract(params.get("image_size")).to_dict(),
    }
