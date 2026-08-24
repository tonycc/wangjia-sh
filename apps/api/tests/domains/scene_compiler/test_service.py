"""SceneCompilerService 出参 LOD URI 签名翻译测试（路线 B）。"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.storage import StorageDownload, StorageObject, StorageObjectStat
from app.db.base import Base
from app.domains.scene_compiler.canonical import sha256_hex
from app.domains.scene_compiler.models import CompiledSceneArtifact
from app.domains.scene_compiler.schemas import (
    ARTIFACT_KIND_PREVIEW,
    COMPILER_VERSION,
    PreviewManifestV1,
)
from app.domains.scene_compiler.service import SceneCompilerService


class _MemoryBody:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.closed = False

    def iter_chunks(self, chunk_size: int = 1024 * 1024):
        for offset in range(0, len(self.data), chunk_size):
            yield self.data[offset : offset + chunk_size]

    def close(self) -> None:
        self.closed = True


class MemoryStorage:
    """签名 URL 形如 https://<prefix>/<path>?expires=N，便于区分桶来源。"""

    def __init__(self, *, prefix: str) -> None:
        self.prefix = prefix
        self.objects: dict[str, bytes] = {}
        self.content_types: dict[str, str] = {}

    def open_object(self, path: str) -> StorageDownload:
        return StorageDownload(
            body=_MemoryBody(self.objects[path]),
            content_type=self.content_types[path],
            content_length=len(self.objects[path]),
        )

    def put_bytes(
        self, path: str, content_type: str, data: bytes, *, public_read: bool = False
    ) -> StorageObject:
        self.objects[path] = data
        self.content_types[path] = content_type
        return StorageObject(path, f"memory://{path}", content_type, len(data))

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://{self.prefix}/{path}?expires={expires_seconds}"

    def stat_object(self, path: str) -> StorageObjectStat:
        return StorageObjectStat(
            path=path,
            content_type=self.content_types[path],
            size_bytes=len(self.objects[path]),
            metadata={},
        )


def _settings() -> SimpleNamespace:
    return SimpleNamespace(storage_url_expire_seconds=600)


def _service(db, general, design) -> SceneCompilerService:
    service = SceneCompilerService(
        db, storage=general, settings=_settings(), design_model_storage=design
    )
    # 本文件用伪造 snapshot 行（无对应 SceneSpec），无法签发与冻结同源的 token。
    # 出参翻译测试只关心 LOD URI，这里注入非空占位 token 以满足响应契约。
    service._issue_manifest_binding_tokens = (  # type: ignore[method-assign]
        lambda **kwargs: {
            binding.slot_id: "bnd1." + "a" * 32 for binding in kwargs["bindings"]
        }
    )
    return service


def _lod(uri: str) -> dict:
    return {
        "lod_id": "lod-1",
        "purpose": "preview",
        "uri": uri,
        "content_hash": "a" * 64,
        "content_version": "v1",
        "format": "glb",
        "byte_size": 128,
        "license_id": "license",
        "quality_version": "v1",
    }


def _manifest_dict(preview_uri: str, render_uri: str) -> dict:
    glb_bytes = b"glb-bytes"
    return {
        "compiler_version": COMPILER_VERSION,
        "scene_spec_content_hash": "b" * 64,
        "compile_input_hash": "c" * 64,
        "glb_content_hash": sha256_hex(glb_bytes),
        "glb_byte_size": len(glb_bytes),
        "asset_bindings_hash": "d" * 64,
        "furniture_bindings": [
            {
                "status": "resolved",
                "slot_id": "slot-1",
                "design_asset_id": "asset-1",
                "preview_lod": _lod(preview_uri),
                "render_lod": _lod(render_uri),
            }
        ],
        "nodes": [],
        "issues": [],
        "camera": {"fov_horizontal_deg": 60},
        "target_room_id": "room-1",
    }


def _persist_artifact(
    tmp_path: Path,
    *,
    preview_uri: str,
    render_uri: str,
):
    """建库 + 真实 artifact 行 + 与行一致的存储对象，返回可调 service 的依赖。"""
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    general = MemoryStorage(prefix="general.test")
    design = MemoryStorage(prefix="design.test")

    glb_bytes = b"glb-bytes"
    manifest_dict = _manifest_dict(preview_uri, render_uri)
    canonical_json = json.dumps(
        PreviewManifestV1.model_validate(manifest_dict).model_dump(mode="json"),
        separators=(",", ":"),
        sort_keys=True,
    )
    manifest_hash = sha256_hex(canonical_json.encode("utf-8"))

    glb_path = "compiled-scenes/t/snap/v/glb.glb"
    manifest_path = "compiled-scenes/t/snap/v/m.manifest.json"
    general.put_bytes(glb_path, "model/gltf-binary", glb_bytes)
    general.put_bytes(manifest_path, "application/json", canonical_json.encode("utf-8"))

    row = CompiledSceneArtifact(
        id="artifact-1",
        tenant_id="t",
        scene_spec_snapshot_id="snap",
        artifact_kind=ARTIFACT_KIND_PREVIEW,
        compiler_version=COMPILER_VERSION,
        scene_spec_content_hash=manifest_dict["scene_spec_content_hash"],
        asset_bindings_hash=manifest_dict["asset_bindings_hash"],
        compile_input_hash=manifest_dict["compile_input_hash"],
        glb_object_path=glb_path,
        glb_content_hash=manifest_dict["glb_content_hash"],
        glb_byte_size=len(glb_bytes),
        glb_content_type="model/gltf-binary",
        manifest_object_path=manifest_path,
        manifest_canonical_json=canonical_json,
        manifest_content_hash=manifest_hash,
    )
    with Session() as db:
        db.add(row)
        db.commit()
    return Session, general, design


def test_storage_scheme_lod_uri_is_signed_via_design_model_bucket(tmp_path: Path) -> None:
    Session, general, design = _persist_artifact(
        tmp_path,
        preview_uri="storage://design-assets/t/a/v/preview_lod1/default/abc.glb",
        render_uri="storage://design-assets/t/a/v/canonical/default/def.glb",
    )
    with Session() as db:
        service = _service(db, general, design)
        row = db.get(CompiledSceneArtifact, "artifact-1")
        response = service._to_response(row, reused=False)

    binding = response.manifest.furniture_bindings[0]
    assert binding.preview_lod is not None
    assert binding.render_lod is not None
    assert binding.preview_lod.uri == (
        "https://design.test/design-assets/t/a/v/preview_lod1/default/abc.glb?expires=600"
    )
    # 出参把 render_lod 别名到 preview_lod1，避免给 C 端签发 canonical
    assert binding.render_lod.uri == binding.preview_lod.uri
    assert "/canonical/" not in binding.render_lod.uri
    # 顶层 glb_url 仍走通用桶
    assert response.glb_url.startswith("https://general.test/compiled-scenes/")
    dumped = response.model_dump(mode="json")
    assert dumped["manifest"]["furniture_bindings"][0]["binding_token"].startswith("bnd1.")


def test_public_https_lod_uri_passes_through_unsigned(tmp_path: Path) -> None:
    Session, general, design = _persist_artifact(
        tmp_path,
        preview_uri="https://cdn.example.com/models/sofa.glb",
        render_uri="https://cdn.example.com/models/sofa-render.glb",
    )
    with Session() as db:
        service = _service(db, general, design)
        row = db.get(CompiledSceneArtifact, "artifact-1")
        response = service._to_response(row, reused=False)

    binding = response.manifest.furniture_bindings[0]
    assert binding.preview_lod is not None
    assert binding.render_lod is not None
    assert binding.preview_lod.uri == "https://cdn.example.com/models/sofa.glb"
    assert binding.render_lod.uri == binding.preview_lod.uri


def test_canonical_manifest_in_db_keeps_storage_scheme_unchanged(tmp_path: Path) -> None:
    """hash 语义锁定：库中 canonical manifest 保持 storage://，翻译只发生在出参。"""
    Session, general, design = _persist_artifact(
        tmp_path,
        preview_uri="storage://design-assets/t/a/v/preview_lod1/default/abc.glb",
        render_uri="storage://design-assets/t/a/v/canonical/default/def.glb",
    )
    with Session() as db:
        service = _service(db, general, design)
        row = db.get(CompiledSceneArtifact, "artifact-1")
        service._to_response(row, reused=False)
        # 翻译后库中 canonical json 仍是 storage:// 形态
        stored = json.loads(row.manifest_canonical_json)
        stored_binding = stored["furniture_bindings"][0]
        assert stored_binding["preview_lod"]["uri"].startswith("storage://")
        assert stored_binding["render_lod"]["uri"].startswith("storage://")
        assert stored_binding["render_lod"]["uri"].endswith(
            "canonical/default/def.glb"
        )
        assert sha256_hex(row.manifest_canonical_json.encode("utf-8")) == (
            row.manifest_content_hash
        )
