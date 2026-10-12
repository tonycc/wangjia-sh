"""派生器版本判断：读派生任务结果清单里的 toolchain.converter_version。

模型派生器 `fbx-obj-derivation-v6`（2026-10-11）起把反绕的三角面翻成朝外；更早版本产出的
外观图约一半三角渲成黑色（碎片状黑白花纹），控制网格的三角绕序也不一致。
"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.domains.design_assets.models import DesignAssetDerivationJob

ORIENTATION_FIX_GENERATION = 6
_CONVERTER_VERSION = re.compile(r"^fbx-obj-derivation-v(\d+)$")


def converter_generation(job: DesignAssetDerivationJob | None) -> int | None:
    """派生任务所用派生器的代数；没有清单或版本号不可识别时返回 None。"""
    manifest = job.result_manifest_json if job is not None else None
    toolchain = manifest.get("toolchain") if isinstance(manifest, dict) else None
    version = toolchain.get("converter_version") if isinstance(toolchain, dict) else None
    match = _CONVERTER_VERSION.match(version) if isinstance(version, str) else None
    return int(match.group(1)) if match else None


def has_orientation_fix(db_session: Session, derivation_job_id: str | None) -> bool:
    job = db_session.get(DesignAssetDerivationJob, derivation_job_id) if derivation_job_id else None
    generation = converter_generation(job)
    return generation is not None and generation >= ORIENTATION_FIX_GENERATION


__all__ = ["ORIENTATION_FIX_GENERATION", "converter_generation", "has_orientation_fix"]
