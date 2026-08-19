"""M4-6 binding_token 不进入任何内容指纹 hash 的契约测试。

设计定案：binding_token 是「上下文签名凭证」（含 room/snapshot/layout_revision/
HMAC 密钥），不是「内容身份」。因此它必须被 asset_bindings_hash /
compile_bindings_hash / manifest_content_hash 排除——否则相同资产绑定在不同
room/快照/密钥下会产生不同缓存键，导致无关重编译或密钥轮换击穿缓存。
"""

from __future__ import annotations

from app.domains.scene_compiler.canonical import (
    asset_bindings_hash,
    compile_bindings_hash,
)
from app.domains.scene_compiler.schemas import (
    DesignAssetBinding,
    DesignAssetBindingResponse,
    LodBinding,
    binding_fingerprint_payload,
)


def _binding(**overrides) -> DesignAssetBinding:
    base = dict(
        status="resolved",
        slot_id="room:sofa:0",
        design_asset_id="asset-1",
        design_asset_code="sofa",
        content_version="v1",
        semantic_category="sofa",
        width_mm=2000.0,
        depth_mm=900.0,
        height_mm=800.0,
        default_orientation_deg=0.0,
        preview_lod=LodBinding(
            lod_id="lod-1",
            purpose="preview",
            uri="storage://lod.glb",
            content_hash="a" * 64,
            content_version="v1",
            format="glb",
            byte_size=1024,
            license_id="lic-1",
            quality_version="q1",
        ),
    )
    base.update(overrides)
    return DesignAssetBinding(**base)


def _response_binding(token: str, **overrides) -> DesignAssetBindingResponse:
    return DesignAssetBindingResponse(
        **_binding(**overrides).model_dump(mode="python"),
        binding_token=token,
    )


def test_binding_fingerprint_payload_excludes_token() -> None:
    """统一指纹投影恒排除 binding_token，其余字段原样保留。"""
    canonical = _binding()
    with_token = _response_binding("bnd1." + "f" * 32)
    assert binding_fingerprint_payload(canonical) == binding_fingerprint_payload(
        with_token
    )
    assert "binding_token" not in binding_fingerprint_payload(with_token)


def test_asset_and_compile_hash_stable_across_tokens() -> None:
    """同一资产绑定、不同 token（不同 room/revision/密钥）→ 绑定 hash 相同。"""
    token_a = _response_binding("bnd1." + "1" * 32)
    token_b = _response_binding("bnd1." + "2" * 32)
    # token 不同（模拟不同 room/revision/密钥签发）
    assert token_a.binding_token != token_b.binding_token
    # 但绑定内容身份 hash 相同
    assert asset_bindings_hash([token_a]) == asset_bindings_hash([token_b])
    assert compile_bindings_hash([token_a]) == compile_bindings_hash([token_b])


def test_hash_changes_when_binding_content_changes() -> None:
    """资产内容身份变化（换资产/换版本）→ hash 变化（漂移检测仍有效）。"""
    v1 = _response_binding("bnd1." + "1" * 32, design_asset_id="asset-1")
    v2 = _response_binding("bnd1." + "1" * 32, design_asset_id="asset-2")
    assert asset_bindings_hash([v1]) != asset_bindings_hash([v2])


def test_hash_changes_when_derivation_job_changes() -> None:
    v1 = _binding(derivation_job_id="job-a")
    v2 = _binding(derivation_job_id="job-b")
    assert asset_bindings_hash([v1]) != asset_bindings_hash([v2])


def test_preview_manifest_response_openapi_requires_binding_token() -> None:
    """响应 Manifest 必须把 furniture_bindings 声明为含必填 binding_token 的类型。"""
    from fastapi.testclient import TestClient

    from app.main import app

    spec = TestClient(app).get("/openapi.json").json()
    schemas = spec["components"]["schemas"]
    compiled = schemas["CompiledPreviewArtifactResponse"]
    manifest_ref = compiled["properties"]["manifest"]["$ref"]
    assert manifest_ref.endswith("PreviewManifestResponse"), manifest_ref
    manifest = schemas["PreviewManifestResponse"]
    bindings = manifest["properties"]["furniture_bindings"]
    item = bindings["items"]
    if "$ref" in item:
        binding_schema = schemas[item["$ref"].rsplit("/", 1)[-1]]
    else:
        binding_schema = item
    assert "binding_token" in binding_schema["properties"]
    assert "binding_token" in binding_schema.get("required", [])
    token_schema = binding_schema["properties"]["binding_token"]
    assert token_schema.get("minLength", 0) >= 1
    # P1：编译钉定的 derivation_job_id 必须下发，供 token 签发按 job 装载快照。
    assert "derivation_job_id" in binding_schema["properties"]
    assert "derivation_job_id" not in binding_schema.get("required", [])
    # 持久化 canonical 仍无 token（可能不出现在 OpenAPI 图中，以 schema 模型为准）
    from app.domains.scene_compiler.schemas import PreviewManifestV1

    canonical = PreviewManifestV1.model_json_schema()
    defs = canonical.get("$defs") or canonical.get("definitions") or {}
    canonical_item = canonical["properties"]["furniture_bindings"]["items"]
    canonical_binding = (
        defs[canonical_item["$ref"].rsplit("/", 1)[-1]]
        if "$ref" in canonical_item
        else canonical_item
    )
    assert "binding_token" not in canonical_binding.get("properties", {})


def test_layout_asset_binding_openapi_requires_nonempty_token() -> None:
    """布局响应对每个 slot 下发必填非空 binding_token。"""
    from fastapi.testclient import TestClient

    from app.main import app

    spec = TestClient(app).get("/openapi.json").json()
    schema = spec["components"]["schemas"]["LayoutAssetBinding"]
    assert "binding_token" in schema["properties"]
    assert "binding_token" in schema.get("required", [])
    token_schema = schema["properties"]["binding_token"]
    assert token_schema.get("minLength", 0) >= 1
    assert "default" not in token_schema
    assert "derivation_job_id" in schema["properties"]
    assert "derivation_job_id" not in schema.get("required", [])


def test_slot_asset_binding_openapi_requires_status_discriminator() -> None:
    """判别联合 status 必须显式必填，不能因默认值从 OpenAPI required 中消失。"""
    from fastapi.testclient import TestClient

    from app.main import app

    spec = TestClient(app).get("/openapi.json").json()
    schemas = spec["components"]["schemas"]
    for name in ("ResolvedSlotBinding", "UnresolvedSlotBinding"):
        schema = schemas[name]
        assert "status" in schema.get("required", []), name
        status_schema = schema["properties"]["status"]
        assert "default" not in status_schema, name
