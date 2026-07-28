"""Q0-Q3 质量门禁的冻结模式契约。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

QUALITY_GATE_CONFIG_V1 = "quality-gate-v1"
QUALITY_MODE_OFF = "off"
QUALITY_MODE_SHADOW = "shadow"
QUALITY_MODE_ENFORCE = "enforce"
QUALITY_MODES = frozenset(
    {QUALITY_MODE_OFF, QUALITY_MODE_SHADOW, QUALITY_MODE_ENFORCE}
)

QualityMode = Literal["off", "shadow", "enforce"]


class QualityGateConfigError(ValueError):
    """冻结的质量门禁配置损坏或版本不受支持。"""


@dataclass(frozen=True)
class QualityGateModes:
    q0: Literal["enforce"]
    q1: Literal["enforce"]
    q2: QualityMode
    q3: QualityMode

    def to_dict(self) -> dict[str, str]:
        return {
            "config_version": QUALITY_GATE_CONFIG_V1,
            "q0_mode": self.q0,
            "q1_mode": self.q1,
            "q2_mode": self.q2,
            "q3_mode": self.q3,
        }


def build_quality_gate_snapshot(
    *,
    q2_mode: QualityMode,
    q3_mode: QualityMode,
) -> dict[str, str]:
    """构建新任务的质量门禁快照；Q0/Q1 永远不可关闭。"""

    return QualityGateModes(
        q0=QUALITY_MODE_ENFORCE,
        q1=QUALITY_MODE_ENFORCE,
        q2=q2_mode,
        q3=q3_mode,
    ).to_dict()


def quality_gate_modes_from_renderer_snapshot(snapshot: object) -> QualityGateModes:
    """读取冻结模式；旧任务没有 quality_gate 时保持历史全部强制语义。"""

    if not isinstance(snapshot, dict):
        raise QualityGateConfigError("renderer 配置快照缺失")
    raw = snapshot.get("quality_gate")
    if raw is None:
        return QualityGateModes(
            q0=QUALITY_MODE_ENFORCE,
            q1=QUALITY_MODE_ENFORCE,
            q2=QUALITY_MODE_ENFORCE,
            q3=QUALITY_MODE_ENFORCE,
        )
    if not isinstance(raw, dict):
        raise QualityGateConfigError("quality_gate 快照不是对象")
    expected_fields = {
        "config_version",
        "q0_mode",
        "q1_mode",
        "q2_mode",
        "q3_mode",
    }
    if set(raw) != expected_fields:
        raise QualityGateConfigError("quality_gate 快照字段不完整或包含未知字段")
    if raw.get("config_version") != QUALITY_GATE_CONFIG_V1:
        raise QualityGateConfigError("quality_gate 快照版本不受支持")
    if (
        raw.get("q0_mode") != QUALITY_MODE_ENFORCE
        or raw.get("q1_mode") != QUALITY_MODE_ENFORCE
    ):
        raise QualityGateConfigError("Q0/Q1 必须固定为 enforce")
    q2_mode = raw.get("q2_mode")
    q3_mode = raw.get("q3_mode")
    if q2_mode not in QUALITY_MODES or q3_mode not in QUALITY_MODES:
        raise QualityGateConfigError("Q2/Q3 模式无效")
    return QualityGateModes(
        q0=QUALITY_MODE_ENFORCE,
        q1=QUALITY_MODE_ENFORCE,
        q2=q2_mode,
        q3=q3_mode,
    )
