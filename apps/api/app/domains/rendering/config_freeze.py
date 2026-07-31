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

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import log_event
from app.core.runtime_config import get_effective_config
from app.domains.ai_models.errors import AiModelNotFoundError
from app.domains.ai_models.models import AiModelConfig
from app.domains.ai_models.service import AiModelService
from app.domains.floorplans.openings import KUJIALE_OPENING_PARSER_VERSION
from app.domains.rendering import error_codes
from app.domains.rendering.control_bundle import (
    CONTROL_BUNDLE_SCHEMA_VERSION,
    CONTROL_RENDERER_VERSION,
    STYLE_REFERENCE_RECIPE_VERSION,
)
from app.domains.rendering.furniture_layout import (
    CATALOG_VERSION as LAYOUT_CATALOG_VERSION,
)
from app.domains.rendering.furniture_layout import (
    RULESET_VERSION as LAYOUT_RULESET_VERSION,
)
from app.domains.rendering.furniture_layout import (
    SCHEMA_VERSION as LAYOUT_SCHEMA_VERSION,
)
from app.domains.rendering.perspective import CAMERA_CONTRACT_VERSION
from app.domains.rendering.prompt import (
    RENDER_PROMPT_TEMPLATE_HASH,
    RENDER_PROMPT_TEMPLATE_VERSION,
)
from app.domains.rendering.quality_gate import (
    QUALITY_MODE_ENFORCE,
    build_quality_gate_snapshot,
)
from app.domains.rendering.recovery_budget import (
    RecoveryBudgetError,
    frozen_call_cost_fen,
)
from app.domains.rendering.recovery_contracts import (
    RECOVERY_MODE_EXECUTE,
    RecoveryContractError,
    RecoveryPolicyV1,
    canonical_recovery_sha256,
)
from app.domains.rendering.semantic_map import SEMANTIC_PALETTE_VERSION
from app.domains.rendering.viewport_contract import (
    CAMERA_VIEWPORT_CONTRACT_VERSION,
    render_size_contract,
)
from app.integrations.ai_render.capabilities import get_capabilities

# 冻结快照整体结构版本:字段增删/语义变化时递增,旧任务凭 version 回放解释。
RENDER_CONFIG_SNAPSHOT_V1 = "render-config-v1"

# 控制图风格:阶段 D 起冻结为算法版本,不再作为管理端运营可选字段。
# 历史任务保留 V1=none、V2=filled、V3=filled_v2、V4=filled_v3 回放；
# 新任务使用 V5=semantic_footprint_v1：白模不再绘制家具实体盒，语义图只绘制
# 带类别颜色的平面落位轮廓。单跳主模型因此不会把代理盒直接当成成品家具，同时
# 仍能获得家具身份、位置、占地尺寸和旋转方向约束。
CONTROL_MAP_STYLE_V1 = "solid"
FURNITURE_CONTROL_STYLE_V1 = "none"
FURNITURE_CONTROL_STYLE_V2 = "filled"
FURNITURE_CONTROL_STYLE_V3 = "filled_v2"
FURNITURE_CONTROL_STYLE_V4 = "filled_v3"
FURNITURE_CONTROL_STYLE_V5 = "semantic_footprint_v1"
FURNITURE_CONTROL_STYLE_VERSION = FURNITURE_CONTROL_STYLE_V5

# 质量配置版本:BasicQualityChecker 阈值口径演进时递增,与 settings 取值无关。
QUALITY_CONFIG_V1 = "quality-v1"
QUALITY_VLM_CONFIG_V1 = "quality-vlm-config-v1"
Q3_SEMANTIC_POLICY_V1 = "q3-semantic-shadow-v1"
Q3_SEMANTIC_POLICY_V2 = "q3-semantic-shadow-v2"
Q3_SEMANTIC_POLICY_V3 = "q3-semantic-shadow-v3"
Q3_SEMANTIC_POLICY_V4 = "q3-semantic-shadow-v4"
Q3_SEMANTIC_POLICY_V5 = "q3-semantic-shadow-v5"
Q3_SEMANTIC_POLICY_VERSION = Q3_SEMANTIC_POLICY_V5
QUALITY_VLM_REQUIRED_IMAGE_COUNT = 4
QUALITY_VLM_DISABLED = "disabled"
QUALITY_VLM_UNAVAILABLE = "unavailable"
QUALITY_VLM_READY = "ready"

# 质量阈值的代码默认(min_width/min_height/require_public_url 目前无 settings 入口,
# 与 BasicQualityChecker 构造默认值保持一致;演进时连同 config_version 一起升)。
QUALITY_MIN_DIMENSION = 256

# params 键级过滤(A7 评审遗留):运营可自由编辑模型 parameters_json,其中若夹带
# 疑似密钥键会随快照明文落库——按键名子串(大小写不敏感)剔除,宁宽勿漏。
_SECRET_LIKE_KEY_PARTS = ("key", "secret", "token", "password")


@dataclass(frozen=True)
class QualityVlmCapabilitiesV1:
    """Quality VLM 的最小可调用能力声明，来自模型 parameters_json.quality_vlm。"""

    supports_multi_image: bool
    supports_structured_json: bool
    max_images: int
    max_pixels_per_image: int
    region: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "supports_multi_image": self.supports_multi_image,
            "supports_structured_json": self.supports_structured_json,
            "max_images": self.max_images,
            "max_pixels_per_image": self.max_pixels_per_image,
            "region": self.region,
        }


class QualityVlmConfigError(ValueError):
    """质量模型冻结/回放配置错误，携带稳定 quality_vlm_config_* 错误码。"""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code


class RecoveryConfigError(ValueError):
    """阶段 C execute 配置未通过冻结预检，建单必须 fail-closed。"""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code


def quality_vlm_response_invalid_retry_budget(snapshot: object) -> int:
    """Return the frozen extra-call budget for strictly invalid provider responses.

    v1 jobs retain their original one-call behavior. v2 and newer jobs get exactly
    one independently recorded compensating call, never a schema relaxation or an
    unbounded retry loop.
    """
    policy_version = snapshot.get("policy_version") if isinstance(snapshot, dict) else None
    if policy_version == Q3_SEMANTIC_POLICY_V1:
        return 0
    if policy_version in {
        Q3_SEMANTIC_POLICY_V2,
        Q3_SEMANTIC_POLICY_V3,
        Q3_SEMANTIC_POLICY_V4,
        Q3_SEMANTIC_POLICY_V5,
    }:
        return 1
    raise QualityVlmConfigError(
        error_codes.QUALITY_VLM_CONFIG_SNAPSHOT_INVALID,
        "质量模型 Q3 policy_version 不受支持",
    )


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


def quality_vlm_capabilities_from_params(
    parameters: dict[str, Any] | None,
) -> QualityVlmCapabilitiesV1:
    """严格读取质量模型能力声明，拒绝把普通图片模型误接为质量 VLM。"""

    raw = (parameters or {}).get("quality_vlm")
    if not isinstance(raw, dict):
        raise QualityVlmConfigError(
            error_codes.QUALITY_VLM_CONFIG_CAPABILITY,
            "质量模型缺少 quality_vlm 能力声明",
        )
    required = {
        "supports_multi_image",
        "supports_structured_json",
        "max_images",
        "max_pixels_per_image",
        "region",
    }
    if set(raw) != required:
        raise QualityVlmConfigError(
            error_codes.QUALITY_VLM_CONFIG_CAPABILITY,
            "质量模型能力字段不完整或包含未知字段",
        )
    if not isinstance(raw["supports_multi_image"], bool) or not raw["supports_multi_image"]:
        raise QualityVlmConfigError(
            error_codes.QUALITY_VLM_CONFIG_CAPABILITY,
            "质量模型必须支持多图输入",
        )
    if (
        not isinstance(raw["supports_structured_json"], bool)
        or not raw["supports_structured_json"]
    ):
        raise QualityVlmConfigError(
            error_codes.QUALITY_VLM_CONFIG_CAPABILITY,
            "质量模型必须支持结构化 JSON 输出",
        )
    max_images = raw["max_images"]
    max_pixels = raw["max_pixels_per_image"]
    region = raw["region"]
    if (
        isinstance(max_images, bool)
        or not isinstance(max_images, int)
        or max_images < QUALITY_VLM_REQUIRED_IMAGE_COUNT
    ):
        raise QualityVlmConfigError(
            error_codes.QUALITY_VLM_CONFIG_CAPABILITY,
            f"质量模型至少支持 {QUALITY_VLM_REQUIRED_IMAGE_COUNT} 张图",
        )
    if isinstance(max_pixels, bool) or not isinstance(max_pixels, int) or max_pixels <= 0:
        raise QualityVlmConfigError(
            error_codes.QUALITY_VLM_CONFIG_CAPABILITY,
            "质量模型 max_pixels_per_image 必须为正整数",
        )
    if not isinstance(region, str) or not region.strip():
        raise QualityVlmConfigError(
            error_codes.QUALITY_VLM_CONFIG_CAPABILITY,
            "质量模型 region 必须为非空字符串",
        )
    return QualityVlmCapabilitiesV1(
        supports_multi_image=True,
        supports_structured_json=True,
        max_images=max_images,
        max_pixels_per_image=max_pixels,
        region=region,
    )


def build_quality_vlm_config_snapshot(
    db_session: Session,
    tenant_id: str,
    quality_model_name: str,
) -> dict[str, Any]:
    """冻结 Q3 质量模型或不可用原因，绝不因 shadow 配置阻断 render job 创建。"""

    base = {
        "config_version": QUALITY_VLM_CONFIG_V1,
        "policy_version": Q3_SEMANTIC_POLICY_VERSION,
    }
    configured_name = quality_model_name.strip()
    if not configured_name:
        return {**base, "status": QUALITY_VLM_DISABLED}
    try:
        entity = AiModelService(db_session).get_entity_by_name(
            tenant_id=tenant_id, name=configured_name
        )
    except AiModelNotFoundError:
        return {
            **base,
            "status": QUALITY_VLM_UNAVAILABLE,
            "configured_name": configured_name,
            "error_code": error_codes.QUALITY_VLM_CONFIG_MISSING,
        }
    if entity.verification_status != "passed":
        return {
            **base,
            "status": QUALITY_VLM_UNAVAILABLE,
            "configured_name": configured_name,
            "config_id": entity.id,
            "error_code": error_codes.QUALITY_VLM_CONFIG_UNVERIFIED,
        }
    try:
        capabilities = quality_vlm_capabilities_from_params(entity.parameters_json)
    except QualityVlmConfigError as error:
        return {
            **base,
            "status": QUALITY_VLM_UNAVAILABLE,
            "configured_name": configured_name,
            "config_id": entity.id,
            "error_code": error.error_code,
        }
    return {
        **base,
        "status": QUALITY_VLM_READY,
        "model": model_snapshot_from_entity(entity),
        "capabilities": capabilities.to_dict(),
    }


def resolve_frozen_quality_vlm_model(
    db_session: Session,
    tenant_id: str,
    snapshot: object,
) -> AiModelConfig:
    """解析 ready 快照对应的实时密钥实体，并防止模型身份/协议静默漂移。"""

    if not isinstance(snapshot, dict):
        raise QualityVlmConfigError(
            error_codes.QUALITY_VLM_CONFIG_SNAPSHOT_INVALID,
            "质量模型快照不是对象",
        )
    if snapshot.get("config_version") != QUALITY_VLM_CONFIG_V1:
        raise QualityVlmConfigError(
            error_codes.QUALITY_VLM_CONFIG_SNAPSHOT_INVALID,
            "质量模型快照版本不受支持",
        )
    if snapshot.get("status") != QUALITY_VLM_READY:
        raise QualityVlmConfigError(
            str(snapshot.get("error_code") or error_codes.QUALITY_VLM_CONFIG_MISSING),
            "质量模型在任务创建时不可用",
        )
    quality_vlm_response_invalid_retry_budget(snapshot)
    try:
        quality_vlm_capabilities_from_params(
            {"quality_vlm": snapshot.get("capabilities")}
        )
    except QualityVlmConfigError as error:
        raise QualityVlmConfigError(
            error_codes.QUALITY_VLM_CONFIG_SNAPSHOT_INVALID,
            f"ready 质量模型快照能力无效: {error}",
        ) from error
    model = snapshot.get("model")
    if not isinstance(model, dict):
        raise QualityVlmConfigError(
            error_codes.QUALITY_VLM_CONFIG_SNAPSHOT_INVALID,
            "ready 质量模型快照缺少 model",
        )
    config_id = model.get("config_id")
    protocol = model.get("protocol")
    model_name = model.get("model")
    if not all(isinstance(value, str) and value for value in (config_id, protocol, model_name)):
        raise QualityVlmConfigError(
            error_codes.QUALITY_VLM_CONFIG_SNAPSHOT_INVALID,
            "ready 质量模型快照身份字段无效",
        )
    entity = resolve_model_entity_by_id(db_session, tenant_id, config_id)
    if entity is None:
        raise QualityVlmConfigError(
            error_codes.QUALITY_VLM_CONFIG_DELETED,
            "冻结质量模型已删除或不属于当前租户",
        )
    if entity.protocol != protocol or entity.model_id != model_name:
        raise QualityVlmConfigError(
            error_codes.QUALITY_VLM_CONFIG_DRIFT,
            "冻结质量模型身份已发生漂移",
        )
    return entity


def _build_optional_model_config_snapshot(
    db_session: Session,
    tenant_id: str,
    model_name: str,
    *,
    role: str,
) -> dict[str, Any] | None:
    """可选模型的非密钥快照；未配置/取不到时返回 None。

    是否允许降级由调用方决定；阶段 C execute 会在本函数返回后执行
    fail-closed preflight。
    """
    if not model_name.strip():
        return None
    try:
        entity = AiModelService(db_session).get_entity_by_name(
            tenant_id=tenant_id, name=model_name.strip()
        )
    except AiModelNotFoundError:
        log_event(
            "render.job.optional_model_snapshot_not_found",
            render_job_tenant=tenant_id,
            role=role,
            model_name=model_name,
        )
        return None
    return model_snapshot_from_entity(entity)


def _model_config_hash(snapshot: object) -> str:
    if not isinstance(snapshot, dict):
        raise RecoveryConfigError(
            error_codes.SYSTEM_RECOVERY_POLICY_INVALID,
            "恢复模型快照不是对象",
        )
    return canonical_recovery_sha256(snapshot)


def _quality_policy_hash(snapshot: object) -> str:
    if not isinstance(snapshot, dict):
        raise RecoveryConfigError(
            error_codes.SYSTEM_RECOVERY_POLICY_INVALID,
            "质量模型快照不是对象",
        )
    return canonical_recovery_sha256(
        {
            "config_version": snapshot.get("config_version"),
            "policy_version": snapshot.get("policy_version"),
            "capabilities": snapshot.get("capabilities"),
        }
    )


def _has_positive_price(value: object) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    if isinstance(value, (int, float)):
        return float(value) > 0
    if isinstance(value, str):
        try:
            return float(value) > 0
        except ValueError:
            return False
    if isinstance(value, dict):
        return any(_has_positive_price(item) for item in value.values())
    return False


def _contains_forbidden_edit_parameters(value: object) -> bool:
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = str(key).lower()
            if "mask" in normalized or "seed" in normalized:
                return True
            if _contains_forbidden_edit_parameters(child):
                return True
    elif isinstance(value, list):
        return any(_contains_forbidden_edit_parameters(item) for item in value)
    return False


def _validate_execute_recovery_preflight(
    policy: RecoveryPolicyV1,
    *,
    primary_model: dict[str, Any],
    repair_model: dict[str, Any] | None,
    backup_model: dict[str, Any] | None,
    quality_vlm: dict[str, Any],
) -> None:
    """在建单时验证 execute 的能力、证据和成本契约。"""

    quality_model: dict[str, Any] | None = None
    if policy.q3_required:
        if quality_vlm.get("status") != QUALITY_VLM_READY:
            raise RecoveryConfigError(
                str(
                    quality_vlm.get("error_code")
                    or error_codes.QUALITY_VLM_CONFIG_MISSING
                ),
                "Q3 enforce 的 execute 需要 ready 的质量模型",
            )
        raw_quality_model = quality_vlm.get("model")
        if not isinstance(raw_quality_model, dict):
            raise RecoveryConfigError(
                error_codes.QUALITY_VLM_CONFIG_SNAPSHOT_INVALID,
                "execute 的质量模型快照缺少 model",
            )
        quality_model = raw_quality_model
        actual_quality_policy_hash = _quality_policy_hash(quality_vlm)
        actual_quality_model_hash = _model_config_hash(quality_model)
        if policy.quality_policy_hash != actual_quality_policy_hash:
            raise RecoveryConfigError(
                error_codes.SYSTEM_RECOVERY_POLICY_INVALID,
                "质量 policy hash 与准入证据不一致",
            )
        if policy.quality_model_config_hash != actual_quality_model_hash:
            raise RecoveryConfigError(
                error_codes.SYSTEM_RECOVERY_POLICY_INVALID,
                "质量模型 hash 与准入证据不一致",
            )

    if not _has_positive_price(primary_model.get("unit_price")):
        raise RecoveryConfigError(
            error_codes.SYSTEM_RECOVERY_POLICY_INVALID,
            "execute 的主模型缺少正数价格快照",
        )
    primary_caps = get_capabilities(str(primary_model.get("protocol") or ""))
    if primary_caps is None or not primary_caps.supports_multi_image:
        raise RecoveryConfigError(
            error_codes.CAPABILITY_MULTI_IMAGE_UNSUPPORTED,
            "execute 的主模型必须支持多图控制输入",
        )

    if repair_model is None:
        raise RecoveryConfigError(
            error_codes.CAPABILITY_RECOVERY_ACTION_UNSUPPORTED,
            "execute 缺少局部 repair 模型",
        )
    repair_caps = get_capabilities(str(repair_model.get("protocol") or ""))
    if (
        repair_caps is None
        or not repair_caps.supports_edit
        or not repair_caps.supports_bbox_edit
    ):
        raise RecoveryConfigError(
            error_codes.CAPABILITY_RECOVERY_ACTION_UNSUPPORTED,
            "局部 repair 模型必须支持 edit 与 bbox",
        )
    if _contains_forbidden_edit_parameters(repair_model.get("params")):
        raise RecoveryConfigError(
            error_codes.CAPABILITY_RECOVERY_ACTION_UNSUPPORTED,
            "repair 模型参数不得包含 mask 或 seed",
        )
    if not _has_positive_price(repair_model.get("unit_price")):
        raise RecoveryConfigError(
            error_codes.SYSTEM_RECOVERY_POLICY_INVALID,
            "execute 的 repair 模型缺少正数价格快照",
        )
    if backup_model is not None:
        backup_caps = get_capabilities(str(backup_model.get("protocol") or ""))
        if backup_caps is None or not backup_caps.supports_multi_image:
            raise RecoveryConfigError(
                error_codes.CAPABILITY_BACKUP_MODEL_UNAVAILABLE,
                "备用模型必须支持多图控制输入",
            )
        if not _has_positive_price(backup_model.get("unit_price")):
            raise RecoveryConfigError(
                error_codes.CAPABILITY_BACKUP_MODEL_UNAVAILABLE,
                "备用模型缺少正数价格快照",
            )
    try:
        frozen_call_cost_fen(primary_model, role="primary")
        frozen_call_cost_fen(repair_model, role="repair")
        if quality_model is not None:
            frozen_call_cost_fen(quality_model, role="quality")
        if backup_model is not None:
            frozen_call_cost_fen(backup_model, role="backup")
    except RecoveryBudgetError as error:
        raise RecoveryConfigError(
            error_codes.SYSTEM_RECOVERY_POLICY_INVALID,
            f"execute 模型价格无法用于成本硬闸: {error}",
        ) from error


def build_recovery_policy_snapshot(
    settings: Settings,
    *,
    primary_model: dict[str, Any],
    repair_model: dict[str, Any] | None,
    backup_model: dict[str, Any] | None,
    quality_vlm: dict[str, Any],
) -> dict[str, Any]:
    """构建并在 execute 时验证阶段 C 的不可变恢复策略。"""

    try:
        policy = RecoveryPolicyV1(
            mode=settings.render_recovery_mode,
            policy_version=settings.render_recovery_policy_version,
            max_generation_attempts=settings.render_recovery_max_generation_attempts,
            max_repair_attempts=settings.render_recovery_max_repair_attempts,
            max_total_cost_fen=settings.render_recovery_max_total_cost_fen,
            deadline_seconds=settings.render_recovery_deadline_seconds,
            quality_admission_decision=settings.render_recovery_quality_admission_decision,
            quality_admission_record_hash=settings.render_recovery_quality_admission_record_hash,
            quality_policy_hash=settings.render_recovery_quality_policy_hash,
            quality_model_config_hash=settings.render_recovery_quality_model_config_hash,
            primary_model_config_hash=_model_config_hash(primary_model),
            repair_model_config_hash=(
                _model_config_hash(repair_model) if repair_model is not None else ""
            ),
            backup_model_config_hash=(
                _model_config_hash(backup_model) if backup_model is not None else None
            ),
            q3_required=settings.render_quality_q3_mode == QUALITY_MODE_ENFORCE,
        )
    except (RecoveryContractError, ValueError) as error:
        raise RecoveryConfigError(
            error_codes.SYSTEM_RECOVERY_POLICY_INVALID,
            f"恢复策略无效: {error}",
        ) from error
    if policy.mode == RECOVERY_MODE_EXECUTE:
        _validate_execute_recovery_preflight(
            policy,
            primary_model=primary_model,
            repair_model=repair_model,
            backup_model=backup_model,
            quality_vlm=quality_vlm,
        )
    return {**policy.canonical_document(), "policy_hash": policy.policy_hash}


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
    repair_snapshot = _build_optional_model_config_snapshot(
        db_session,
        tenant_id,
        effective.render_repair_model_name,
        role="repair",
    )
    backup_snapshot = _build_optional_model_config_snapshot(
        db_session,
        tenant_id,
        effective.render_backup_model_name,
        role="backup",
    )
    quality_vlm_snapshot = build_quality_vlm_config_snapshot(
        db_session, tenant_id, effective.render_quality_model_name
    )
    # 三图 style_ref 配方只允许供应商已验证的 edit 链路。历史模型配置可能没有
    # render_mode；此时按协议能力推导，而不是继续回退 reference，避免新任务在
    # 付费调用前必然失败。显式配置仍优先，错误值继续由 preflight fail-closed。
    render_mode = resolve_render_mode(model_snapshot)
    # 新任务统一使用显式 3:4 竖版输出，不再让供应商模型配置中的默认尺寸决定画幅。
    size_contract = render_size_contract()
    size_contract_payload = size_contract.to_dict()
    input_contract = {
        "structure_parser_version": KUJIALE_OPENING_PARSER_VERSION,
        "layout_schema_version": LAYOUT_SCHEMA_VERSION,
        "layout_catalog_version": LAYOUT_CATALOG_VERSION,
        "layout_ruleset_version": LAYOUT_RULESET_VERSION,
        "camera_contract_version": CAMERA_CONTRACT_VERSION,
        "viewport_contract_version": CAMERA_VIEWPORT_CONTRACT_VERSION,
        "control_bundle_schema_version": CONTROL_BUNDLE_SCHEMA_VERSION,
        "control_renderer_version": CONTROL_RENDERER_VERSION,
        "semantic_palette_version": SEMANTIC_PALETTE_VERSION,
        "control_map_style": CONTROL_MAP_STYLE_V1,
        "furniture_control_style": FURNITURE_CONTROL_STYLE_VERSION,
        "render_mode": render_mode,
        "prompt_template_version": RENDER_PROMPT_TEMPLATE_VERSION,
        "prompt_template_hash": RENDER_PROMPT_TEMPLATE_HASH,
        "size_contract": size_contract_payload,
        "size_contract_hash": canonical_recovery_sha256(size_contract_payload),
        "style_reference_mode": effective.render_style_reference_mode,
        "style_reference_recipe_version": STYLE_REFERENCE_RECIPE_VERSION,
    }
    return {
        "version": RENDER_CONFIG_SNAPSHOT_V1,
        "control_map_style": CONTROL_MAP_STYLE_V1,
        "furniture_control_style": FURNITURE_CONTROL_STYLE_VERSION,
        "render_mode": render_mode,
        "model": model_snapshot,
        "repair_model": repair_snapshot,
        "backup_model": backup_snapshot,
        "quality": build_quality_config_snapshot(effective),
        "quality_gate": build_quality_gate_snapshot(
            q2_mode=effective.render_quality_q2_mode,
            q3_mode=effective.render_quality_q3_mode,
        ),
        "quality_vlm": quality_vlm_snapshot,
        "recovery": build_recovery_policy_snapshot(
            effective,
            primary_model=model_snapshot,
            repair_model=repair_snapshot,
            backup_model=backup_snapshot,
            quality_vlm=quality_vlm_snapshot,
        ),
        "size_contract": size_contract_payload,
        "input_contract": input_contract,
    }


def resolve_render_mode(model_snapshot: dict[str, Any]) -> str:
    """解析模型渲染模式；缺省时按协议能力选择安全可用值。

    新三图链要求 edit。当前生产协议 ali_multimodal 已在能力矩阵声明
    supports_edit；存量模型配置缺少 render_mode 时应自动冻结为 edit。未知或不支持
    edit 的协议仍回退 reference，由后续 ControlBundle preflight 按实际角色拦截。
    """
    params = model_snapshot.get("params")
    if isinstance(params, dict) and params.get("render_mode") is not None:
        return str(params["render_mode"])
    protocol = str(model_snapshot.get("protocol") or "")
    capabilities = get_capabilities(protocol)
    if capabilities is not None and capabilities.supports_edit:
        return "edit"
    return "reference"
