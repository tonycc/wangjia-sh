"""资产绑定不可变 token（binding_token）签发与校验。

设计目标（审核 P1-6）：客户端在预览/布局页所见绑定，提交渲染时原样回传一个
**不透明 token**；服务端据此 fail-closed 检测「预览后到提交前的任何漂移」——
包括同一 design_asset_version_id 下重新派生产生新 derivation job / artifact
（version_id 检测不到）、产物对象内容被覆盖、资产下线、slot 从 unresolved 变
resolved 等。token 覆盖完整 artifact 集（缺失以 null 进摘要），不向客户端暴露
ai_control/appearance_ref 等内部派生产物的原始 hash。

token 形式：``bnd1.<hmac-sha256-hex[:32]>``。HMAC 输入为规范化 JSON 文档，
密钥取 settings.jwt_secret_key（本地有默认值；生产强制显式配置，见 config.py）。
客户端只负责原样回传，不参与构造。
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

# token 版本前缀：规范化文档结构或密钥用途变化时递增，使旧 token 显式失效。
BINDING_TOKEN_VERSION = "bnd1"
# 绑定解析规则版本：resolver 选择逻辑（profile/派生规则）变化时递增，纳入摘要。
BINDING_RECIPE_VERSION = "binding-recipe-v1"


def _canonical_json(document: dict[str, Any]) -> bytes:
    return json.dumps(
        document,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def binding_token_document(
    *,
    tenant_id: str,
    structure_snapshot_id: str,
    room_id: str,
    slot_id: str,
    status: str,
    asset_id: str | None,
    design_asset_version_id: str | None,
    derivation_job_id: str | None,
    profile_hash: str | None,
    artifact_hashes: dict[tuple[str, str], str | None],
    unresolved_reason: str | None = None,
    layout_revision: int = 0,
) -> dict[str, Any]:
    """构造 binding_token 的规范化摘要文档（不下发客户端，仅服务端 HMAC 输入）。

    artifact_hashes 必须覆盖全部 BINDING_TOKEN_PURPOSES（缺失值为 None），使
    「预览时无某产物、后来派生成功」改变摘要 → 旧 token 失效。
    """
    return {
        "tenant_id": tenant_id,
        "structure_snapshot_id": structure_snapshot_id,
        "room_id": room_id,
        "slot_id": slot_id,
        "status": status,
        "asset_id": asset_id,
        "design_asset_version_id": design_asset_version_id,
        "derivation_job_id": derivation_job_id,
        "profile_hash": profile_hash,
        "binding_recipe_version": BINDING_RECIPE_VERSION,
        "unresolved_reason": unresolved_reason,
        "layout_revision": layout_revision,
        # 按 "purpose/variant" 排序，缺失为 null
        "artifact_hashes": {
            f"{purpose}/{variant}": artifact_hashes.get((purpose, variant))
            for purpose, variant in sorted(artifact_hashes)
        },
    }


def compute_binding_token(document: dict[str, Any], secret_key: str) -> str:
    """对规范化文档计算 HMAC，返回带版本前缀的 token。"""
    payload = _canonical_json(document)
    sig = hmac.new(secret_key.encode("utf-8"), payload, hashlib.sha256).hexdigest()[:32]
    return f"{BINDING_TOKEN_VERSION}.{sig}"


def verify_binding_token(
    token: str, document: dict[str, Any], secret_key: str
) -> bool:
    """常量时间校验 token 是否与重算的规范化文档一致。"""
    if not token or not token.startswith(f"{BINDING_TOKEN_VERSION}."):
        return False
    expected = compute_binding_token(document, secret_key)
    return hmac.compare_digest(token, expected)
