"""渲染失败错误码分组模块(阶段 A / Task A1,设计 §11.1)。

现状问题:失败码散落在 structure_validation / pipeline / quality 各处,且 provider 层
直接把 Python 异常类名(如 ``AiRenderTransientError``)落进 failure_code,消费方(对账、
运营报表、前端提示)无法按"输入错 / 供应商错 / 资产错 / 质量错"聚合统计。

本模块只做一件事:定义八大分组的稳定新码常量,并提供旧码 → 新码的纯映射函数。
独立成模块而非塞进 quality.py 或 pipeline.py,是因为它被 structure/pipeline/quality
三方共同消费,放进任何一方都会形成循环依赖;且纯常量+纯函数,无运行时校验、不读库
(YAGNI:旧码迁移在 Task A8 统一做,本模块只交付契约)。
"""

# ---------------------------------------------------------------------------
# 分组前缀(与 §11.1 命名一致;group_of 返回值即这些常量)
# ---------------------------------------------------------------------------

PREFIX_INPUT = "input"  # 结构、空间、布局或机位输入错误
PREFIX_CAPABILITY = "capability"  # 模型与控制信号不兼容
PREFIX_PROVIDER = "provider"  # 超时、限流、5xx、请求失败或响应缺失
PREFIX_ASSET = "asset"  # 文件损坏、尺寸、存储或 URL 问题
PREFIX_QUALITY_TECHNICAL = "quality_technical"  # 空白、纯色、线框、过曝等
PREFIX_QUALITY_STRUCTURE = "quality_structure"  # 门窗、核心家具、空间类型或机位漂移
PREFIX_QUALITY_EDIT = "quality_edit"  # 局部修复漂移
PREFIX_SYSTEM = "system"  # 数据库、租约、对象存储和内部异常

# ---------------------------------------------------------------------------
# 稳定新码常量(码值 = 分组前缀 + 语义后缀;常量名 = 码值大写)
# ---------------------------------------------------------------------------

# input_*:结构/空间/布局/机位输入错误
INPUT_STRUCTURE_EMPTY = "input_structure_empty"  # 构建后无任何有效房间
INPUT_STRUCTURE_ROOM_MISSING = "input_structure_room_missing"  # 目标房间不存在
INPUT_STRUCTURE_ROOM_INVALID = "input_structure_room_invalid"  # 目标房间几何无效
INPUT_STRUCTURE_TYPE_UNKNOWN = "input_structure_type_unknown"  # 供应商结构元素类型无法识别
INPUT_CONTROL_MAP_FAILED = "input_control_map_failed"  # 控制图构建失败
INPUT_CONTROL_MAP_SIGNATURE_FAILED = "input_control_map_signature_failed"
INPUT_CONTROL_MAP_OBJECT_UNREADABLE = "input_control_map_object_unreadable"
INPUT_CONTROL_MAP_HASH_MISMATCH = "input_control_map_hash_mismatch"
INPUT_CONTROL_BUNDLE_INVALID = "input_control_bundle_invalid"
INPUT_STYLE_REFERENCE_MISSING = "input_style_reference_missing"
INPUT_CAMERA_INVALID = "input_camera_invalid"  # 机位坐标非有限或越出合理范围
INPUT_CONTROL_SIZE_MISMATCH = "input_control_size_mismatch"  # 控制图尺寸/宽高比与尺寸契约不符
INPUT_VIEWPORT_MISMATCH = "input_viewport_mismatch"
# 冻结输入快照损坏:scene/job 已绑定快照但取不到/校验失败/字段残缺——
# §4 原则 #10「配置变更只影响新任务」:硬失败,绝不回退运行时重解(§6.1)
INPUT_SNAPSHOT_INVALID = "input_snapshot_invalid"

# capability_*:模型与控制信号不兼容
CAPABILITY_PROTOCOL_UNKNOWN = "capability_protocol_unknown"  # 协议不在能力矩阵内
CAPABILITY_CONTROL_ROLE_UNSUPPORTED = "capability_control_role_unsupported"
CAPABILITY_MULTI_IMAGE_UNSUPPORTED = "capability_multi_image_unsupported"
CAPABILITY_STYLE_REFERENCE_REQUIRES_EDIT = (
    "capability_style_reference_requires_edit"
)
CAPABILITY_RECOVERY_ACTION_UNSUPPORTED = "capability_recovery_action_unsupported"
CAPABILITY_BACKUP_MODEL_UNAVAILABLE = "capability_backup_model_unavailable"

# provider_*:超时、限流、5xx、请求失败、响应缺失
PROVIDER_TIMEOUT = "provider_timeout"
PROVIDER_RATE_LIMITED = "provider_rate_limited"  # 熔断/并发容量耗尽
PROVIDER_ERROR = "provider_error"  # 其余供应商错误的通用归口

# asset_*:文件损坏、尺寸、存储、URL
ASSET_EMPTY = "asset_empty"
ASSET_MISSING = "asset_missing"
ASSET_URL_MISSING = "asset_url_missing"
ASSET_URL_UNREACHABLE = "asset_url_unreachable"
ASSET_DIMENSIONS_INVALID = "asset_dimensions_invalid"
ASSET_SCENE_ASSET_MISSING = "asset_scene_asset_missing"

# quality_technical_*:空白、纯色、线框、过曝
QUALITY_TECHNICAL_BLANK = "quality_technical_blank"
QUALITY_TECHNICAL_WIREFRAME_LEAK = "quality_technical_wireframe_leak"
QUALITY_TECHNICAL_REJECTED = "quality_technical_rejected"  # 质检未给出具体 issue 的兜底

# quality_technical_*:Q1 技术质量报告 issue 码(阶段 B1 / Task B1.4,设计 §6.2、
# 计划 §4.3)。报告路径专用——旧 raise 路径(BasicQualityChecker)继续产出
# asset_empty/blank_or_solid_image 等旧码;新旧码的对应关系版本化维护在
# quality_rules/q1_technical.py 的兼容适配器,本模块不反向映射(避免与
# A1 旧码→分组码的 to_grouped_code 归口混淆)。
QUALITY_TECHNICAL_DECODE_FAILED = "quality_technical_decode_failed"  # 截断/损坏不可完整解码
# 声明 MIME/扩展名 ≠ 实际格式
QUALITY_TECHNICAL_FORMAT_MISMATCH = "quality_technical_format_mismatch"
QUALITY_TECHNICAL_DIMENSIONS_INVALID = "quality_technical_dimensions_invalid"  # 低于最小宽高
# 宽高比偏离尺寸契约(相对容差版本化,见 quality_rules/q1_technical)
QUALITY_TECHNICAL_ASPECT_RATIO_MISMATCH = "quality_technical_aspect_ratio_mismatch"
# 留痕 content hash ≠ 字节 SHA-256
QUALITY_TECHNICAL_HASH_MISMATCH = "quality_technical_hash_mismatch"
QUALITY_TECHNICAL_OBJECT_MISSING = "quality_technical_object_missing"  # 对象路径缺失/不可访问
# 对象路径在但字节取不到(评测期存储读取失败/对象已清理):产物存在而无法
# 核验,属资产质量结论(FAIL)。与 worker 日志码
# QUALITY_SYSTEM_ASSET_BYTES_UNAVAILABLE(评测系统自身状态,不翻转裁决)
# 严格分工——同一事件的两个侧面,归口词表不混用。
QUALITY_TECHNICAL_BYTES_UNAVAILABLE = "quality_technical_bytes_unavailable"
# 规则引擎自身异常兜底(解码零像素、单测夹具组装错误等)——不属于被评测
# 资产的质量结论,报告 decision=UNKNOWN(证据不足而非失败,§5.3 词表)。
QUALITY_SYSTEM_REPORT_FAILED = "quality_system_report_failed"
# quality_system_*:评测任务自身告警(阶段 B1 / Task B1.6,设计 §10)——
# 质量 worker 结构化日志的 error_code 词表;只描述评测系统自身状态,
# 与被评测资产的质量结论(quality_technical_*/quality_input_*)严格分离。
# 资产内容已变,provenance 挂接跳过(§10「旧任务不得写 provenance」)
QUALITY_SYSTEM_REPORT_STALE_ASSET = "quality_system_report_stale_asset"
# 回放上下文物化失败(冻结快照残缺/损坏)——按缺失记,不回退运行时重解
QUALITY_SYSTEM_CONTEXT_INVALID = "quality_system_context_invalid"
# 对象存储取资产字节失败——缺失语义交 Q1 裁决,不炸任务
QUALITY_SYSTEM_ASSET_BYTES_UNAVAILABLE = "quality_system_asset_bytes_unavailable"
# generation attempt 解析走了 (scene, generation) 终态 fallback(P1-2):
# 质量事件先于 attempt.asset_id 提交可见时按场景唯一终态 generation
# attempt 兜底,留此码以便审计/监控区分主路径与兜底路径(纯观察项,
# 不翻转裁决、不进报告 issue)
QUALITY_SYSTEM_ATTEMPT_FALLBACK = "quality_system_attempt_fallback"

# quality_technical_* / quality_wireframe_*:Q2 图像伪影报告 issue 码
# (阶段 B1 / Task B1.5,设计 §6.3、计划 §4.3)。shadow 报告路径专用——
# 阈值 INITIAL 未校准(quality_rules/q2_artifacts.Q2_THRESHOLDS_V1),绝不
# 进入 hard gate;pipeline 层 looks_like_wireframe_leak 既有 hard check
# 继续产出旧码 wireframe_leak(§6.2 兼容回归钉住,本块不影响其裁决)。
QUALITY_TECHNICAL_OVEREXPOSED = "quality_technical_overexposed"  # 严重过曝(高光裁切)
QUALITY_TECHNICAL_UNDEREXPOSED = "quality_technical_underexposed"  # 严重欠曝(阴影裁切)
# 四边固定色带/黑边/白边超宽(异常裁切类,承接 Q1 规范化策略声明的 Q2 归口)
QUALITY_TECHNICAL_ABNORMAL_BORDER = "quality_technical_abnormal_border"
# 图像损坏(§6.3 归口决策):只覆盖**部分解码/局部伪影**——严格解码失败的
# 整图截断/坏字节属 Q1(quality_technical_decode_failed),本码不重复裁决;
# 局部解码失败靠 PIL LOAD_TRUNCATED_IMAGES 容忍解码后由统一色块探测器
# 捕获(解码填充色带/异常色块),局部与全图统一色块共用本码。
QUALITY_TECHNICAL_CORRUPTION = "quality_technical_corruption"
# 线框泄漏(归 Q2,§6.2):细线连通区域覆盖率超阈,按覆盖率分 local/global;
# global 触发时抑制 local(取最强一条,码多重集合不双计——版本化钉在
# q2_artifacts 模块 docstring)。
QUALITY_WIREFRAME_LEAK_LOCAL = "quality_wireframe_leak_local"
QUALITY_WIREFRAME_LEAK_GLOBAL = "quality_wireframe_leak_global"

# quality_structure_*: Q3 结构语义报告 issue 码（阶段 B2 / Task B2.1）。
# 这些码描述 VLM 已确认的视觉结构事实，不用于 provider/解析错误；后者在 B2.4
# 降级为 UNKNOWN 并走 quality_vlm_* 运行错误码。
QUALITY_STRUCTURE_ROOM_TYPE_MISMATCH = "quality_structure_room_type_mismatch"
QUALITY_STRUCTURE_OPENING_MISSING = "quality_structure_opening_missing"
QUALITY_STRUCTURE_OPENING_UNEXPECTED = "quality_structure_opening_unexpected"
QUALITY_STRUCTURE_OPENING_POSITION_DRIFT = "quality_structure_opening_position_drift"
QUALITY_STRUCTURE_FURNITURE_MISSING = "quality_structure_furniture_missing"
QUALITY_STRUCTURE_FURNITURE_POSITION_DRIFT = "quality_structure_furniture_position_drift"
QUALITY_STRUCTURE_CAMERA_COMPOSITION_DRIFT = "quality_structure_camera_composition_drift"
QUALITY_STRUCTURE_WIREFRAME_OR_PLACEHOLDER = "quality_structure_wireframe_or_placeholder"
QUALITY_STRUCTURE_SEVERE_DRIFT = "quality_structure_severe_drift"

# quality_vlm_config_*: Q3 模型配置/冻结上下文错误。B2 shadow 仅将其记录为
# UNKNOWN，绝不改变 selected、scene/job 或用户配额。
QUALITY_VLM_CONFIG_MISSING = "quality_vlm_config_missing"
QUALITY_VLM_CONFIG_UNVERIFIED = "quality_vlm_config_unverified"
QUALITY_VLM_CONFIG_CAPABILITY = "quality_vlm_config_capability"
QUALITY_VLM_CONFIG_SNAPSHOT_INVALID = "quality_vlm_config_snapshot_invalid"
QUALITY_VLM_CONFIG_DELETED = "quality_vlm_config_deleted"
QUALITY_VLM_CONFIG_DRIFT = "quality_vlm_config_drift"
QUALITY_VLM_TIMEOUT = "quality_vlm_timeout"
QUALITY_VLM_RATE_LIMITED = "quality_vlm_rate_limited"
QUALITY_VLM_PROVIDER_ERROR = "quality_vlm_provider_error"
QUALITY_VLM_RESPONSE_INVALID = "quality_vlm_response_invalid"
QUALITY_VLM_RESPONSE_TOO_LARGE = "quality_vlm_response_too_large"
QUALITY_VLM_INTERRUPTED = "quality_vlm_interrupted"

# quality_edit_*:阶段 C 局部修复区域、比较与候选裁决码。C1 只冻结词表，
# 具体 writer/状态机由 C2-C8 接入。
QUALITY_EDIT_REGION_INVALID = "quality_edit_region_invalid"
QUALITY_EDIT_REGION_UNSAFE = "quality_edit_region_unsafe"
QUALITY_EDIT_REJECTED_DRIFT = "quality_edit_rejected_drift"
QUALITY_EDIT_REJECTED_QUALITY = "quality_edit_rejected_quality"
QUALITY_EDIT_COMPARISON_UNCERTAIN = "quality_edit_comparison_uncertain"

# quality_input_*:Q0 输入一致性对账 issue 码(阶段 B1 / Task B1.3,设计 §6.1)。
# 独立于 quality_technical_*(Q1 产物技术质量):Q0 只对账留痕/冻结输入,不解码产物。
QUALITY_INPUT_HASH_MISMATCH = "quality_input_hash_mismatch"  # 跨记录 hash/identity 不一致
QUALITY_INPUT_BUNDLE_MISMATCH = "quality_input_bundle_mismatch"  # 记录实发 ≠ 当前重建控制包
QUALITY_INPUT_CONFIG_MISMATCH = "quality_input_config_mismatch"  # renderer config hash 三方不符
# 控制图 role/delivery/content_hash 与实发留痕不符
QUALITY_INPUT_CONTROL_MAP_MISMATCH = "quality_input_control_map_mismatch"
QUALITY_INPUT_PROVENANCE_MISSING = "quality_input_provenance_missing"  # 缺失冻结/留痕数据
# 留痕 schema/version 漂移(ControlBundle schema / 质量配置 version)
QUALITY_INPUT_SCHEMA_VERSION_DRIFT = "quality_input_schema_version_drift"
# preflight 回放失败但资产已产出:生产前置闸已裁决(§6.1),Q0 只留痕(warning,不翻转裁决)
QUALITY_INPUT_PREFLIGHT_REPLAY_FAILED = "quality_input_preflight_replay_failed"

# system_*:数据库、租约、对象存储、内部异常;也是未知码的统一归口
SYSTEM_INTERNAL = "system_internal"
SYSTEM_RECOVERY_POLICY_INVALID = "system_recovery_policy_invalid"
SYSTEM_RECOVERY_DECISION_INVALID = "system_recovery_decision_invalid"
SYSTEM_RECOVERY_BUDGET_EXHAUSTED = "system_recovery_budget_exhausted"
SYSTEM_RECOVERY_DEADLINE_EXCEEDED = "system_recovery_deadline_exceeded"
SYSTEM_CANDIDATE_SELECTION_UNCERTAIN = "system_candidate_selection_uncertain"
SYSTEM_AUTOMATIC_RECOVERY_EXHAUSTED = "system_automatic_recovery_exhausted"

# ---------------------------------------------------------------------------
# 旧码 → 新码映射(旧码仍由 structure_validation/pipeline/quality 产出,
# Task A8 才迁到新码;此前消费方用 to_grouped_code 归一)
# ---------------------------------------------------------------------------

LEGACY_TO_GROUPED: dict[str, str] = {
    # 结构类(structure_validation.py)→ input 组
    "structure_empty": INPUT_STRUCTURE_EMPTY,
    "structure_room_missing": INPUT_STRUCTURE_ROOM_MISSING,
    "structure_room_invalid": INPUT_STRUCTURE_ROOM_INVALID,
    "structure_unknown_type": INPUT_STRUCTURE_TYPE_UNKNOWN,
    "style_reference_missing": INPUT_STYLE_REFERENCE_MISSING,
    "input_camera_contract_invalid": INPUT_VIEWPORT_MISMATCH,
    # pipeline 控制图失败 → input 组
    "control_map_failed": INPUT_CONTROL_MAP_FAILED,
    # provider 类:现泄露 Python 异常类名 → provider 组
    "AiRenderError": PROVIDER_ERROR,
    "AiRenderTimeoutError": PROVIDER_TIMEOUT,
    "AiRenderTransientError": PROVIDER_ERROR,
    "AiRenderRetryExhaustedError": PROVIDER_ERROR,
    "AiRenderCircuitOpenError": PROVIDER_RATE_LIMITED,
    "AiRenderCapacityError": PROVIDER_RATE_LIMITED,
    # 质检类(quality.py)→ asset / quality_technical 组
    "asset_empty": ASSET_EMPTY,
    "asset_missing": ASSET_MISSING,
    "asset_url_missing": ASSET_URL_MISSING,
    "asset_url_unreachable": ASSET_URL_UNREACHABLE,
    "asset_dimensions_invalid": ASSET_DIMENSIONS_INVALID,
    "scene_asset_missing": ASSET_SCENE_ASSET_MISSING,
    "blank_or_solid_image": QUALITY_TECHNICAL_BLANK,
    "wireframe_leak": QUALITY_TECHNICAL_WIREFRAME_LEAK,
    "quality_rejected": QUALITY_TECHNICAL_REJECTED,
}

# 分组前缀 → 组名。注意 quality_* 三兄弟共享 "quality" 头,判断时需先长后短。
_GROUP_PREFIXES: tuple[tuple[str, str], ...] = (
    ("input_", PREFIX_INPUT),
    ("capability_", PREFIX_CAPABILITY),
    ("provider_", PREFIX_PROVIDER),
    ("asset_", PREFIX_ASSET),
    ("quality_technical_", PREFIX_QUALITY_TECHNICAL),
    ("quality_structure_", PREFIX_QUALITY_STRUCTURE),
    ("quality_edit_", PREFIX_QUALITY_EDIT),
    ("system_", PREFIX_SYSTEM),
)


def to_grouped_code(old_code: str) -> str:
    """旧码 → 新分组码。

    - 旧码命中映射表:返回对应新码;
    - 已是新码(带分组前缀):原样返回(幂等,消费方无需先判断新旧);
    - 未知码:归 ``system_internal``,不静默透传,避免裸异常名再泄露给消费方。
    """
    if old_code in LEGACY_TO_GROUPED:
        return LEGACY_TO_GROUPED[old_code]
    if any(old_code.startswith(prefix) for prefix, _ in _GROUP_PREFIXES):
        return old_code
    return SYSTEM_INTERNAL


def group_of(code: str) -> str:
    """返回码所属分组(取值与 PREFIX_* 常量一致)。旧码先经 to_grouped_code 归一。"""
    grouped = to_grouped_code(code)
    for prefix, group in _GROUP_PREFIXES:
        if grouped.startswith(prefix):
            return group
    # to_grouped_code 已把未知码归 system_internal,理论不可达;保底归 system
    return PREFIX_SYSTEM
