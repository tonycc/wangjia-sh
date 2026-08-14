import hashlib
import json
import math
import os
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.domains.design_assets.artifact_profiles import (
    DERIVATION_PROFILE_VERSION,
    derivation_profile_hash,
)
from app.domains.design_assets.derivation import (
    DERIVATION_MANIFEST_FILE_NAME,
    ConverterArtifactV1,
    DerivationError,
    DerivationManifestV1,
    SubprocessDerivationConverter,
    build_derivation_request,
    load_derivation_manifest,
    write_derivation_request,
)

SOURCE_HASH = "a" * 64


def _artifact(
    purpose: str,
    relative_path: str,
    *,
    variant: str = "default",
) -> dict:
    if purpose in {"plan_2d", "appearance_ref"}:
        return {
            "purpose": purpose,
            "variant": variant,
            "relative_path": relative_path,
            "format": "webp",
            "mime_type": "image/webp",
            "pixel_width": 512,
            "pixel_height": 512,
        }
    return {
        "purpose": purpose,
        "variant": variant,
        "relative_path": relative_path,
        "format": "glb",
        "mime_type": "model/gltf-binary",
        "triangle_count": 100,
        "vertex_count": 120,
        "material_count": 1,
        "draw_call_count": 1,
        "max_texture_edge_px": 0 if purpose == "ai_control" else 256,
    }


def _manifest() -> dict:
    return {
        "schema_version": "derivation-manifest-v1",
        "profile_version": DERIVATION_PROFILE_VERSION,
        "profile_hash": derivation_profile_hash(),
        "source_content_hash": SOURCE_HASH,
        "canonical_frame_version": 1,
        "canonical_forward_axis": "+Z",
        "source_to_canonical_matrix": [
            1,
            0,
            0,
            0,
            0,
            1,
            0,
            0,
            0,
            0,
            1,
            0,
            0,
            0,
            0,
            1,
        ],
        "canonical_bounds": {
            "min_m": [-0.5, 0, -0.5],
            "max_m": [0.5, 1, 0.5],
        },
        "toolchain": {
            "runtime": "fixture",
            "runtime_version": "1",
            "converter_version": "1",
            "optimizer_version": "1",
        },
        "artifacts": [
            _artifact("canonical", "canonical.glb"),
            _artifact("plan_2d", "plan_2d.webp"),
            _artifact("preview_lod1", "preview_lod1.glb"),
            _artifact("preview_lod2", "preview_lod2.glb"),
            _artifact("ai_control", "ai_control.glb"),
            _artifact("appearance_ref", "appearance/front.webp", variant="front"),
        ],
    }


def _workspace(tmp_path: Path):
    source = tmp_path / "source.fbx"
    source.write_bytes(b"fbx")
    output = tmp_path / "output"
    output.mkdir()
    request = build_derivation_request(
        job_id="job",
        tenant_id="tenant",
        design_asset_id="asset",
        design_asset_version_id="version",
        source_content_hash=SOURCE_HASH,
        source_file=source,
        output_directory=output,
    )
    request_path = write_derivation_request(tmp_path / "request.json", request)
    return source, output, request, request_path


def _write_manifest_outputs(output: Path, manifest: dict) -> None:
    for artifact in manifest["artifacts"]:
        path = output / artifact["relative_path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"output")
    (output / DERIVATION_MANIFEST_FILE_NAME).write_text(
        json.dumps(manifest), encoding="utf-8"
    )


def test_builds_frozen_request_with_absolute_paths(tmp_path: Path) -> None:
    source, output, request, request_path = _workspace(tmp_path)

    assert request.source_file == str(source.resolve())
    assert request.output_directory == str(output.resolve())
    assert request.profile_version == DERIVATION_PROFILE_VERSION
    assert request.profile_hash == derivation_profile_hash()
    assert request.conversion_input_hash == hashlib.sha256(source.read_bytes()).hexdigest()
    assert request.conversion_input_hash != request.source_content_hash
    assert request.canonical_frame.up_axis == "+Y"
    assert request.canonical_frame.forward_axis == "+Z"
    assert json.loads(request_path.read_text(encoding="utf-8"))["schema_version"] == (
        "derivation-request-v1"
    )


def test_request_rejects_symlink_output_directory(tmp_path: Path) -> None:
    source = tmp_path / "source.fbx"
    source.write_bytes(b"fbx")
    actual_output = tmp_path / "actual-output"
    actual_output.mkdir()
    linked_output = tmp_path / "linked-output"
    linked_output.symlink_to(actual_output, target_is_directory=True)

    with pytest.raises(DerivationError) as captured:
        build_derivation_request(
            job_id="job",
            tenant_id="tenant",
            design_asset_id="asset",
            design_asset_version_id="version",
            source_content_hash=SOURCE_HASH,
            source_file=source,
            output_directory=linked_output,
        )

    assert captured.value.code == "DERIVATION_OUTPUT_UNSAFE"


def test_manifest_rejects_non_finite_canonical_bounds() -> None:
    manifest = _manifest()
    manifest["canonical_bounds"]["max_m"][2] = math.inf

    with pytest.raises(ValidationError, match="finite values"):
        DerivationManifestV1.model_validate(manifest)


def test_manifest_requires_exact_purpose_set_and_glb_metrics() -> None:
    missing = _manifest()
    missing["artifacts"] = missing["artifacts"][:-1]
    with pytest.raises(ValidationError, match="purpose set mismatch"):
        DerivationManifestV1.model_validate(missing)

    glb = _artifact("preview_lod1", "preview.glb")
    glb.pop("triangle_count")
    with pytest.raises(ValidationError, match="GLB metrics are required"):
        ConverterArtifactV1.model_validate(glb)


@pytest.mark.parametrize(
    "unsafe_path",
    ["../escape.glb", "/tmp/escape.glb", "nested\\escape.glb"],
)
def test_manifest_rejects_unsafe_artifact_paths(unsafe_path: str) -> None:
    artifact = _artifact("canonical", unsafe_path)
    with pytest.raises(ValidationError, match="safe POSIX relative path"):
        ConverterArtifactV1.model_validate(artifact)


def test_load_manifest_resolves_only_regular_files_inside_output(tmp_path: Path) -> None:
    _, output, _, _ = _workspace(tmp_path)
    manifest = _manifest()
    _write_manifest_outputs(output, manifest)

    parsed, artifacts = load_derivation_manifest(
        output,
        expected_profile_hash=derivation_profile_hash(),
        expected_source_hash=SOURCE_HASH,
    )

    assert parsed.schema_version == "derivation-manifest-v1"
    assert {artifact.declaration.purpose for artifact in artifacts} == {
        "canonical",
        "plan_2d",
        "preview_lod1",
        "preview_lod2",
        "ai_control",
        "appearance_ref",
    }
    assert all(artifact.path.is_file() for artifact in artifacts)


def test_load_manifest_rejects_symlink_output(tmp_path: Path) -> None:
    _, output, _, _ = _workspace(tmp_path)
    manifest = _manifest()
    _write_manifest_outputs(output, manifest)
    external = tmp_path / "external.glb"
    external.write_bytes(b"external")
    canonical = output / "canonical.glb"
    canonical.unlink()
    canonical.symlink_to(external)

    with pytest.raises(DerivationError) as captured:
        load_derivation_manifest(
            output,
            expected_profile_hash=derivation_profile_hash(),
            expected_source_hash=SOURCE_HASH,
        )

    assert captured.value.code == "DERIVATION_OUTPUT_UNSAFE"


def test_subprocess_converter_uses_no_shell_and_drops_cloud_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, output, request, request_path = _workspace(tmp_path)
    _write_manifest_outputs(output, _manifest())
    captured: dict = {}

    class Process:
        pid = 123

        def wait(self, timeout: int | None = None) -> int:
            captured["timeout"] = timeout
            return 0

    def fake_popen(command, **kwargs):
        captured["command"] = command
        captured.update(kwargs)
        return Process()

    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "must-not-leak")
    monkeypatch.setenv("AI_INTERIOR_OBJECT_STORAGE_SECRET_ACCESS_KEY", "must-not-leak")
    monkeypatch.setattr(subprocess, "Popen", fake_popen)

    converter = SubprocessDerivationConverter(("converter", "--fixed"), timeout_seconds=9)
    converter.convert(request_path=request_path, request=request, workspace=tmp_path)

    assert captured["command"] == (
        "converter",
        "--fixed",
        "--request",
        str(request_path),
    )
    assert captured["shell"] is False
    assert captured["start_new_session"] is True
    assert captured["timeout"] == 9
    assert "AWS_SECRET_ACCESS_KEY" not in captured["env"]
    assert "AI_INTERIOR_OBJECT_STORAGE_SECRET_ACCESS_KEY" not in captured["env"]
    assert Path(captured["env"]["HOME"]).is_relative_to(tmp_path)


def test_subprocess_converter_kills_process_group_on_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, request, request_path = _workspace(tmp_path)
    calls: list[tuple[str, int]] = []

    class Process:
        pid = 456

        def wait(self, timeout: int | None = None) -> int:
            if timeout is not None:
                raise subprocess.TimeoutExpired(cmd="converter", timeout=timeout)
            calls.append(("wait", self.pid))
            return -9

    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: Process())
    monkeypatch.setattr(os, "killpg", lambda pid, sig: calls.append(("kill", pid)))

    converter = SubprocessDerivationConverter(("converter",), timeout_seconds=1)
    with pytest.raises(DerivationError) as captured:
        converter.convert(request_path=request_path, request=request, workspace=tmp_path)

    assert captured.value.code == "DERIVATION_TIMEOUT"
    assert calls == [("kill", 456), ("wait", 456)]


@pytest.mark.parametrize(
    ("return_code", "diagnostic", "expected_code"),
    [
        (-9, b"Killed\n", "DERIVATION_RESOURCE_LIMIT"),
        (
            70,
            b"DERIVATION_ERROR[DERIVATION_STATIC_MESH_REQUIRED]: contains armature\n",
            "DERIVATION_STATIC_MESH_REQUIRED",
        ),
    ],
)
def test_subprocess_converter_maps_resource_and_structured_converter_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    return_code: int,
    diagnostic: bytes,
    expected_code: str,
) -> None:
    _, _, request, request_path = _workspace(tmp_path)

    class Process:
        pid = 789

        def wait(self, timeout: int | None = None) -> int:
            return return_code

    def fake_popen(*args, **kwargs):
        kwargs["stdout"].write(diagnostic)
        return Process()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)

    converter = SubprocessDerivationConverter(("converter",), timeout_seconds=5)
    with pytest.raises(DerivationError) as captured:
        converter.convert(request_path=request_path, request=request, workspace=tmp_path)

    assert captured.value.code == expected_code
