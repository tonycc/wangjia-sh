"""阶段 C 自动恢复的冻结价格与 deadline 纯函数。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, Decimal, InvalidOperation


class RecoveryBudgetError(ValueError):
    """冻结价格或 deadline 输入不满足 fail-closed 预算约束。"""


@dataclass(frozen=True)
class RecoveryActionCostsV1:
    """一次恢复动作的保守成本上界，单位为分。"""

    generation_fen: int
    repair_fen: int
    backup_fen: int | None
    quality_vlm_fen_per_candidate: int


def frozen_call_cost_fen(model_snapshot: object, *, role: str) -> int:
    """读取单次调用价格并向上取整到分。

    图片模型允许 ``unit_price`` 直接为数字/数字字符串，或使用
    ``{"per_image": value, ...}``。token 模型必须在 ``params`` 中显式冻结
    ``max_call_cost_fen``，真实 token 单价仍用于事后核算；缺少该上界时不能用于
    execute 成本硬闸，因此 fail-closed。
    """

    if not isinstance(model_snapshot, dict):
        raise RecoveryBudgetError(f"{role} 模型快照缺失")
    raw_price = model_snapshot.get("unit_price")
    if isinstance(raw_price, dict):
        keys = set(raw_price)
        allowed_metadata = {"currency", "pricing_version"}
        if "per_image" in keys:
            if not keys <= {"per_image", *allowed_metadata}:
                raise RecoveryBudgetError(f"{role} 单图价格含不支持字段")
            _validate_cny_price_metadata(raw_price, role=role)
            raw_price = raw_price["per_image"]
        elif keys & {"per_input_token", "per_output_token"}:
            if not keys <= {
                "per_input_token",
                "per_output_token",
                *allowed_metadata,
            }:
                raise RecoveryBudgetError(f"{role} token 价格含不支持字段")
            _validate_cny_price_metadata(raw_price, role=role)
            _validate_token_rates(raw_price, role=role)
            return _frozen_max_call_cost_fen(model_snapshot, role=role)
        else:
            raise RecoveryBudgetError(f"{role} 价格必须包含 per_image 或 token 单价")
    if isinstance(raw_price, bool) or raw_price is None:
        raise RecoveryBudgetError(f"{role} 单次价格无效")
    try:
        price = Decimal(str(raw_price))
    except (InvalidOperation, ValueError) as error:
        raise RecoveryBudgetError(f"{role} 单次价格无效") from error
    if not price.is_finite() or price <= 0:
        raise RecoveryBudgetError(f"{role} 单次价格必须为正数")
    return int((price * 100).quantize(Decimal("1"), rounding=ROUND_CEILING))


def _validate_cny_price_metadata(price: dict, *, role: str) -> None:
    currency = price.get("currency", "CNY")
    if not isinstance(currency, str) or currency.upper() != "CNY":
        raise RecoveryBudgetError(f"{role} 价格币种必须为 CNY")
    pricing_version = price.get("pricing_version")
    if pricing_version is not None and (
        not isinstance(pricing_version, str) or not pricing_version.strip()
    ):
        raise RecoveryBudgetError(f"{role} pricing_version 无效")


def _frozen_max_call_cost_fen(model_snapshot: dict, *, role: str) -> int:
    params = model_snapshot.get("params")
    raw_cap = params.get("max_call_cost_fen") if isinstance(params, dict) else None
    if isinstance(raw_cap, bool) or not isinstance(raw_cap, int) or raw_cap <= 0:
        raise RecoveryBudgetError(f"{role} token 价格缺少正整数 max_call_cost_fen")
    return raw_cap


def _validate_token_rates(price: dict, *, role: str) -> None:
    rates: list[Decimal] = []
    for key in ("per_input_token", "per_output_token"):
        if key not in price:
            continue
        raw = price[key]
        if isinstance(raw, bool):
            raise RecoveryBudgetError(f"{role} token 单价无效")
        try:
            rate = Decimal(str(raw))
        except (InvalidOperation, ValueError) as error:
            raise RecoveryBudgetError(f"{role} token 单价无效") from error
        if not rate.is_finite() or rate < 0:
            raise RecoveryBudgetError(f"{role} token 单价无效")
        rates.append(rate)
    if not rates or not any(rate > 0 for rate in rates):
        raise RecoveryBudgetError(f"{role} token 单价必须至少有一项为正数")


def recovery_action_costs(
    *,
    primary_model: object,
    repair_model: object,
    backup_model: object | None,
    quality_model: object | None,
    max_quality_calls_per_candidate: int = 2,
) -> RecoveryActionCostsV1:
    """计算 generation/repair/backup 加候选 Q3 的保守动作成本。"""

    if max_quality_calls_per_candidate < 0:
        raise RecoveryBudgetError("每个候选的 quality VLM 调用上限不能为负数")
    if quality_model is None:
        quality_fen = 0
    elif max_quality_calls_per_candidate < 1:
        raise RecoveryBudgetError("每个候选的 quality VLM 调用上限必须为正数")
    else:
        quality_fen = (
            frozen_call_cost_fen(quality_model, role="quality")
            * max_quality_calls_per_candidate
        )
    primary_fen = frozen_call_cost_fen(primary_model, role="primary")
    repair_fen = frozen_call_cost_fen(repair_model, role="repair")
    backup_fen = (
        frozen_call_cost_fen(backup_model, role="backup")
        if backup_model is not None
        else None
    )
    return RecoveryActionCostsV1(
        generation_fen=primary_fen + quality_fen,
        repair_fen=repair_fen + quality_fen,
        backup_fen=(backup_fen + quality_fen if backup_fen is not None else None),
        quality_vlm_fen_per_candidate=quality_fen,
    )


def recovery_deadline_exceeded(
    *,
    started_at: datetime | None,
    deadline_seconds: int,
    now: datetime | None = None,
) -> bool:
    """判断从初次 generation attempt 开始的恢复 deadline 是否已到期。"""

    if started_at is None or deadline_seconds <= 0:
        raise RecoveryBudgetError("恢复 deadline 缺少开始时间或正数秒数")
    normalized_start = (
        started_at
        if started_at.tzinfo is not None
        else started_at.replace(tzinfo=UTC)
    )
    current = now or datetime.now(UTC)
    normalized_now = current if current.tzinfo is not None else current.replace(tzinfo=UTC)
    return normalized_now >= normalized_start + timedelta(seconds=deadline_seconds)


def quality_model_from_renderer_snapshot(
    snapshot: object, *, required: bool = True
) -> object | None:
    """从完整 renderer 快照提取冻结 quality model。

    shadow 模式允许模型未配置或创建时不可用，此时调用方可传
    ``required=False`` 并按零次 Q3 调用计费。
    """

    if not isinstance(snapshot, dict):
        raise RecoveryBudgetError("renderer 配置快照缺失")
    quality_vlm = snapshot.get("quality_vlm")
    if not isinstance(quality_vlm, dict) or not isinstance(
        quality_vlm.get("model"), dict
    ):
        if not required:
            return None
        raise RecoveryBudgetError("quality 模型快照缺失")
    return quality_vlm["model"]
