"""资产绑定不可变 token 签发与校验（BINDING-CONTEXT-001-C：仅保留 bnd2 binding-set token）。

BINDING-CONTEXT-001-C 干净切换：bnd1 逐 slot token 与旧 asset_bindings 提交路径
已全部删除。唯一渲染提交方式是 prepare 持久化快照 + 单个 ``bnd2.<preparation_id>.<sig>``
binding-set token。HMAC 输入为规范化 JSON 文档，密钥取 settings.jwt_secret_key。
客户端只负责原样回传，不参与构造。
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any


def _canonical_json(document: dict[str, Any]) -> bytes:
    return json.dumps(
        document,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


# ---------------------------------------------------------------------------
# bnd2：binding-set token（规格 §5）
#
# bnd2 定义为「持久化 prepare 快照 + 单个 binding-set token」：
# ``bnd2.<preparation_id>.<hmac[:32]>``。HMAC 覆盖快照身份字段（见规格 §5.4），
# 客户端只回传这一个 token；服务端据此装载持久化快照，不逐 slot 重解析。
# ---------------------------------------------------------------------------

BINDING_SET_TOKEN_VERSION = "bnd2"


def binding_set_token_document(
    *,
    preparation_id: str,
    tenant_id: str,
    identity_user_id: str | None,
    structure_snapshot_id: str,
    layout_revision: int,
    solver_version: str,
    style_template_id: str | None,
    resolver_context_hash: str,
    binding_set_hash: str,
    expires_at: str,
) -> dict[str, Any]:
    """binding-set token 的规范化 HMAC 文档（不下发客户端）。"""
    return {
        "token_version": BINDING_SET_TOKEN_VERSION,
        "scope": "render",
        "preparation_id": preparation_id,
        "tenant_id": tenant_id,
        "identity_user_id": identity_user_id,
        "structure_snapshot_id": structure_snapshot_id,
        "layout_revision": layout_revision,
        "solver_version": solver_version,
        "style_template_id": style_template_id,
        "resolver_context_hash": resolver_context_hash,
        "binding_set_hash": binding_set_hash,
        "expires_at": expires_at,
    }


def compute_binding_set_token(document: dict[str, Any], secret_key: str) -> str:
    """对 binding-set 文档计算 HMAC，返回 ``bnd2.<preparation_id>.<sig>``。"""
    payload = _canonical_json(document)
    sig = hmac.new(secret_key.encode("utf-8"), payload, hashlib.sha256).hexdigest()[:32]
    return f"{BINDING_SET_TOKEN_VERSION}.{document['preparation_id']}.{sig}"


def parse_binding_set_token(token: str) -> tuple[str, str] | None:
    """解析 ``bnd2.<preparation_id>.<sig>``；非法/非 bnd2 返回 None。"""
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != BINDING_SET_TOKEN_VERSION:
        return None
    return parts[1], parts[2]


def verify_binding_set_token(
    token: str, document: dict[str, Any], secret_key: str
) -> bool:
    """常量时间校验 binding-set token 是否与重算文档一致。"""
    parsed = parse_binding_set_token(token)
    if parsed is None or parsed[0] != document.get("preparation_id"):
        return False
    expected = compute_binding_set_token(document, secret_key)
    return hmac.compare_digest(token, expected)
