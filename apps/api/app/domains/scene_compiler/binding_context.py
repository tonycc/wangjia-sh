"""绑定解析上下文（BindingResolverContextV2）单一事实源。

设计（#5 规格 §4.1）：编译、冻结兼容重解析、缓存漂移校验和未来的 prepare/token
校验都必须通过同一工厂构造本上下文，禁止各入口自行加载部分参数。
`resolver_context_hash` 覆盖共享身份字段以及 prepare/SceneSpec 使用的空间上下文投影，
不含签名 URL、token 或 ready asset 全目录；ready 目录变化只在重新解析结果变化时
通过 `binding_result_hash` 反映。
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from sqlalchemy.orm import Session

from app.db import models as db_models
from app.domains.scene_compiler.canonical import canonical_json_bytes, sha256_hex
from app.domains.scene_compiler.schemas import (
    DesignAssetBinding,
    binding_fingerprint_payload,
)
from app.domains.scene_compiler.spatial_context import (
    SpatialContext,
    spatial_context_set_document,
)
from app.domains.styles.style_kit import (
    StyleKitError,
    validate_style_kit_integrity,
)

BINDING_RESOLVER_CONTEXT_SCHEMA_VERSION = "binding-resolver-context-v3"
# 解析规则版本：resolver 选择逻辑或上下文口径变化时递增，纳入摘要。
BINDING_RECIPE_VERSION = "binding-recipe-v4"


class BindingContextError(ValueError):
    """上下文构造失败（StyleKit 不一致等），调用方应 fail-closed。"""


@dataclass(frozen=True, slots=True)
class BindingResolverContextV2:
    """决定家具 slot 最终选中资产的完整身份输入（不可变）。

    style_template_id 为 None 表示显式无风格（layout 展示口径）；
    此时 style_kit_config/style_kit_revision/style_kit_content_hash 均为 None。
    """

    tenant_id: str
    style_template_id: str | None
    style_kit_config: dict | None
    style_kit_revision: int | None
    style_kit_content_hash: str | None
    category_map: dict[str, tuple[str, ...]]
    name_hints: tuple[tuple[str, str], ...]
    resolver_context_hash: str
    spatial_context: SpatialContext | None = None

    def with_spatial_context(self, spatial_context: SpatialContext) -> BindingResolverContextV2:
        context_hash = compute_resolver_context_hash(
            tenant_id=self.tenant_id,
            style_template_id=self.style_template_id,
            style_kit_revision=self.style_kit_revision,
            style_kit_content_hash=self.style_kit_content_hash,
            category_map=self.category_map,
            name_hints=self.name_hints,
            spatial_contexts=(spatial_context,),
        )
        return replace(
            self,
            spatial_context=spatial_context,
            resolver_context_hash=context_hash,
        )

    def with_spatial_contexts(
        self, spatial_contexts: list[SpatialContext]
    ) -> BindingResolverContextV2:
        context_hash = compute_resolver_context_hash(
            tenant_id=self.tenant_id,
            style_template_id=self.style_template_id,
            style_kit_revision=self.style_kit_revision,
            style_kit_content_hash=self.style_kit_content_hash,
            category_map=self.category_map,
            name_hints=self.name_hints,
            spatial_contexts=tuple(spatial_contexts),
        )
        return replace(self, resolver_context_hash=context_hash)


def _category_map_payload(
    category_map: dict[str, tuple[str, ...]],
) -> list[dict]:
    # key 字典序规范化；每个候选数组保持业务优先级顺序（不重排）
    return [
        {"source": key, "candidates": list(category_map[key])}
        for key in sorted(category_map.keys())
    ]


def _name_hints_payload(
    name_hints: tuple[tuple[str, str], ...],
) -> list[dict]:
    # 保持 resolver 实际消费顺序（loader 已按 sort_order, created_at, id 稳定排序）
    return [{"needle": needle, "category": category} for needle, category in name_hints]


def compute_resolver_context_hash(
    *,
    tenant_id: str,
    style_template_id: str | None,
    style_kit_revision: int | None,
    style_kit_content_hash: str | None,
    category_map: dict[str, tuple[str, ...]],
    name_hints: tuple[tuple[str, str], ...],
    spatial_contexts: tuple[SpatialContext, ...] = (),
) -> str:
    """身份字段规范化 JSON 的 SHA-256；无风格场景用显式 null，不省略字段。"""
    payload = {
        "schema_version": BINDING_RESOLVER_CONTEXT_SCHEMA_VERSION,
        "tenant_id": tenant_id,
        "binding_recipe_version": BINDING_RECIPE_VERSION,
        "style_template_id": style_template_id,
        "style_kit_revision": style_kit_revision,
        "style_kit_content_hash": style_kit_content_hash,
        "category_map": _category_map_payload(category_map),
        "name_hints": _name_hints_payload(name_hints),
        "spatial_contexts": spatial_context_set_document(list(spatial_contexts)),
    }
    return sha256_hex(canonical_json_bytes(payload))


def build_binding_resolver_context(
    db_session: Session,
    *,
    tenant_id: str,
    style_template_id: str | None,
) -> BindingResolverContextV2:
    """按请求/房间批次加载一次的统一上下文工厂。

    每个入口只调用本函数，不重复加载或重组 category_map/name_hints，避免 N+1
    与口径漂移。StyleKit 缺失组合或 hash 不符时 fail-closed。
    """
    # 延迟导入：catalog → assets → binding_context 存在循环，运行期打破。
    from app.domains.scene_compiler.catalog import (
        load_name_hints,
        load_semantic_category_map,
    )

    category_map = load_semantic_category_map(db_session, tenant_id=tenant_id)
    name_hints = load_name_hints(db_session, tenant_id=tenant_id)

    style_kit_config: dict | None = None
    style_kit_revision: int | None = None
    style_kit_content_hash: str | None = None

    if style_template_id is not None:
        template = db_session.get(db_models.StyleTemplate, style_template_id)
        if template is None:
            raise BindingContextError(f"style template not found: {style_template_id}")
        # 四字段要么全空（历史无 StyleKit 行，按显式无风格口径处理），
        # 要么全部有效；任何部分组合（含 schema 为 NULL 或旧版本）一律 fail-closed，
        # 与 freezing 的 load_validated_style_kit 保持一致。
        fields = (
            template.style_kit_schema_version,
            template.style_kit_config,
            template.style_kit_revision,
            template.style_kit_content_hash,
        )
        if all(f is None for f in fields):
            pass  # 历史无 StyleKit：显式无风格
        elif any(f is None for f in fields):
            raise BindingContextError(
                f"style template {style_template_id} has partial style kit fields"
            )
        else:
            try:
                parsed = validate_style_kit_integrity(
                    config=template.style_kit_config,
                    content_hash=template.style_kit_content_hash,
                    revision=template.style_kit_revision,
                    schema_version=template.style_kit_schema_version,
                )
            except StyleKitError as exc:
                raise BindingContextError(
                    f"style kit integrity failed for {style_template_id}: {exc}"
                ) from exc
            style_kit_config = parsed.model_dump(mode="python")
            style_kit_revision = template.style_kit_revision
            style_kit_content_hash = template.style_kit_content_hash

    context_hash = compute_resolver_context_hash(
        tenant_id=tenant_id,
        style_template_id=style_template_id,
        style_kit_revision=style_kit_revision,
        style_kit_content_hash=style_kit_content_hash,
        category_map=category_map,
        name_hints=name_hints,
        spatial_contexts=(),
    )
    return BindingResolverContextV2(
        tenant_id=tenant_id,
        style_template_id=style_template_id,
        style_kit_config=style_kit_config,
        style_kit_revision=style_kit_revision,
        style_kit_content_hash=style_kit_content_hash,
        category_map=category_map,
        name_hints=name_hints,
        spatial_context=None,
        resolver_context_hash=context_hash,
    )


def _canonical_uri(uri: str | None) -> str | None:
    """canonical storage handle：仅保留 storage:// 句柄，签名 URL（http/https）返回 None。

    签名 URL 含过期时间/签名参数，随每次签发变化，不能进入内容身份摘要；
    storage:// 句柄是稳定的对象路径身份。
    """
    if uri is None:
        return None
    if uri.startswith("storage://"):
        return uri
    if uri.startswith("http://") or uri.startswith("https://"):
        return None
    return uri


def _binding_result_payload(binding: DesignAssetBinding) -> dict:
    """binding_result_hash 专用投影：排除 binding_token，并将各 LOD 的 uri
    归一为 canonical storage handle（签名 URL 以 null 入摘要）。

    与 binding_fingerprint_payload 的区别：后者保留原始 uri（可能是签名 URL），
    会导致 hash 随签发抖动；本投影保证同内容不同签名 URL 得到相同 hash。
    """
    payload = binding_fingerprint_payload(binding)
    for lod_key in ("preview_lod", "render_lod", "plan_2d", "preview_lod1", "preview_lod2"):
        lod = payload.get(lod_key)
        if isinstance(lod, dict) and "uri" in lod:
            lod["uri"] = _canonical_uri(lod.get("uri"))
    return payload


def compute_binding_result_hash(binding: DesignAssetBinding) -> str:
    """单 slot 解析结果身份：排除 token 与签名 URL，规范化 JSON + SHA-256。

    新资产加入但不改变该 slot 选择结果时 hash 不变（token 保持有效）；类别/名称
    提示/风格绑定/资产状态或候选排序变化导致结果变化时 hash 变化（token 失效）。
    """
    return sha256_hex(canonical_json_bytes(_binding_result_payload(binding)))
