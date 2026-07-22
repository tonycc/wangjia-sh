#!/usr/bin/env python3
"""运行 QUALITY-001 固定夹具的 production Blender 验收闭环。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

API_ROOT = Path(__file__).resolve().parents[1]
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.domains.rendering.pbr_quality import (  # noqa: E402
    QualityGateResult,
    default_quality_config,
    quality_config_hash,
    run_post_render_gate,
    run_pre_render_gate,
)
from app.domains.scene_compiler.assets import (  # noqa: E402
    ReadyDesignAsset,
    ReadyLod,
    ReadyPbrMaterial,
)
from app.domains.scene_compiler.compiler import (  # noqa: E402
    compile_render_scene_package,
)
from app.domains.scenes.schemas import SceneSpecV1  # noqa: E402
from app.integrations.scene_renderer.blender import (  # noqa: E402
    BlenderSceneRendererAdapter,
)
from app.integrations.scene_renderer.bundle import (  # noqa: E402
    bundle_manifest_canonical_json,
    bundle_manifest_content_hash,
)
from app.integrations.scene_renderer.canonical import (  # noqa: E402
    canonical_json_bytes,
    sha256_hex,
)

ALL_FIXTURES = (
    "bedroom-rect-pbr",
    "bedroom-compact-multi-opening",
    "living-rect-openings",
    "living-l-shape",
)
DEFAULT_FIXTURES = ("bedroom-rect-pbr", "living-rect-openings")
FIXTURES_ROOT = API_ROOT / "eval" / "renderer-fixtures"


def _json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _transpose_matrix(values: list[float]) -> tuple[float, ...]:
    """Convert the legacy spike column-major calibration to row-major V2."""
    return tuple(float(values[column * 4 + row]) for row in range(4) for column in range(4))


def _content_type(path: Path) -> str:
    return "image/jpeg" if path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"


def build_fixture_package(
    fixture_id: str, *, fixtures_root: Path = FIXTURES_ROOT
):
    """Compile one checked-in renderer fixture into production package V2."""
    fixture_dir = fixtures_root / fixture_id
    cache_dir = fixtures_root / "_asset-cache"
    spec = SceneSpecV1.model_validate_json((fixture_dir / "scene_spec.json").read_bytes())
    legacy_package = _json(fixture_dir / "package.json")
    compiler_manifest = _json(fixture_dir / "compiler_manifest.json")
    legacy_furniture = {
        item["semantic_id"]: item
        for item in legacy_package["instances"]
        if item["kind"] == "furniture"
    }
    notices = _json(cache_dir / "furniture-notices.json")
    notices_by_code = {item["code"]: item for item in notices["assets"]}
    local_by_object_path: dict[str, Path] = {}
    ready_assets: list[ReadyDesignAsset] = []

    for binding in compiler_manifest["furniture_bindings"]:
        legacy = legacy_furniture[binding["slot_id"]]
        code = binding["design_asset_code"]
        lod = binding["render_lod"]
        digest = lod["content_hash"]
        local_path = cache_dir / "by-hash" / digest
        if not local_path.is_file() or sha256_hex(local_path.read_bytes()) != digest:
            raise RuntimeError(f"家具缓存缺失或 hash 不匹配: {code}")
        object_path = f"quality001-assets/{digest}.glb"
        local_by_object_path[object_path] = local_path
        notice = notices_by_code[code]
        render_lod = ReadyLod(
            id=lod["lod_id"],
            purpose="render",
            uri=object_path,
            content_hash=digest,
            content_version=lod["content_version"],
            format="glb",
            byte_size=local_path.stat().st_size,
            license_id=notice["license_name"],
            quality_version="render-001-accepted",
        )
        preview_lod = ReadyLod(
            id=binding["preview_lod"]["lod_id"],
            purpose="preview",
            uri=object_path,
            content_hash=digest,
            content_version=lod["content_version"],
            format="glb",
            byte_size=local_path.stat().st_size,
            license_id=notice["license_name"],
            quality_version="render-001-accepted",
        )
        ready_assets.append(
            ReadyDesignAsset(
                id=binding["design_asset_id"],
                code=code,
                content_version=binding["content_version"],
                semantic_category=binding["semantic_category"],
                width_mm=binding["width_mm"],
                depth_mm=binding["depth_mm"],
                height_mm=binding["height_mm"],
                default_orientation_deg=binding["default_orientation_deg"],
                preview_lod=preview_lod,
                render_lod=render_lod,
                canonical_frame_version=1,
                source_to_canonical_matrix=_transpose_matrix(
                    legacy["source_to_canonical_matrix"]
                ),
                canonical_bounds={
                    "min_m": legacy["canonical_bounds_min_m"],
                    "max_m": legacy["canonical_bounds_max_m"],
                },
                canonical_forward_axis="+Z",
            )
        )

    ready_materials: list[ReadyPbrMaterial] = []
    source_bindings = compiler_manifest["material_bindings"]
    white_plaster = next(
        item for item in source_bindings if item["code"] == "skfb_white_plaster_ceiling"
    )
    for original_binding in source_bindings:
        is_wall = original_binding["slot"] == "wall"
        binding = white_plaster if is_wall else original_binding
        slot = original_binding["slot"]
        texture_files: dict[str, dict[str, Any]] = {}
        texture_uris: dict[str, str | None] = {}
        for name in ("base_color", "normal", "roughness", "metallic", "ao"):
            uri = binding.get(f"{name}_uri")
            if not uri:
                texture_uris[f"{name}_uri"] = None
                continue
            local_path = (fixture_dir / uri).resolve()
            blob = local_path.read_bytes()
            digest = sha256_hex(blob)
            object_path = f"quality001-textures/{digest}{local_path.suffix.lower()}"
            local_by_object_path[object_path] = local_path
            texture_uris[f"{name}_uri"] = object_path
            texture_files[name] = {
                "object_path": object_path,
                "sha256": digest,
                "byte_size": len(blob),
                "content_type": _content_type(local_path),
                "license_id": "CC-BY-4.0",
                "quality_version": "render-001-accepted",
            }
        render_params = dict(binding.get("render_params") or {})
        render_params["texture_files"] = texture_files
        if is_wall:
            render_params["material_usage"] = "white_latex_wall"
            render_params.update(
                {
                    "surface_preset": "white_latex",
                    "base_color_factor": [0.92, 0.92, 0.90, 1.0],
                    "metallic_factor": 0.0,
                    "roughness_factor": 0.72,
                }
            )
        ready_materials.append(
            ReadyPbrMaterial(
                id=(
                    "quality001-white-latex-wall-v1"
                    if is_wall
                    else binding["pbr_material_asset_id"]
                ),
                code="skfb_white_latex_wall" if is_wall else binding["code"],
                content_version=binding["content_version"],
                texture_set_hash=binding["texture_set_hash"],
                semantic_category=slot,
                semantic_tags=("white", "latex", "matte") if is_wall else (),
                physical_width_mm=binding["physical_width_mm"],
                physical_height_mm=binding["physical_height_mm"],
                render_params=render_params,
                **texture_uris,
            )
        )

    compiled = compile_render_scene_package(
        spec,
        tenant_id="tenant-quality001",
        render_job_id="job-quality001",
        render_scene_id=f"scene-{fixture_id}",
        scene_spec_snapshot_id=f"snap-{fixture_id}",
        render_artifact_id=f"artifact-{fixture_id}",
        render_glb_object_path=f"quality001-compiled/{fixture_id}/render.glb",
        render_manifest_object_path=(
            f"quality001-compiled/{fixture_id}/render-package.json"
        ),
        ready_assets=ready_assets,
        ready_materials=ready_materials,
    )
    return compiled, local_by_object_path


def _stage_inputs(compiled, local_by_object_path: dict[str, Path], output_dir: Path) -> None:
    inputs_dir = output_dir / "inputs"
    inputs_dir.mkdir()
    render_glb = inputs_dir / "render.glb"
    render_glb.write_bytes(compiled.glb_bytes)
    package_path = inputs_dir / "render-package.json"
    package_path.write_text(compiled.stamped_package_json, encoding="utf-8")
    local_by_object_path[compiled.package.render_glb.object_path] = render_glb
    local_by_object_path[compiled.package.manifest_object.object_path] = package_path
    staged = {}
    for object_path, local_path in sorted(local_by_object_path.items()):
        blob = local_path.read_bytes()
        staged[object_path] = {
            "local_path": str(local_path.resolve()),
            "sha256": sha256_hex(blob),
            "byte_size": len(blob),
            "content_type": "application/octet-stream",
            "kind": "other",
        }
    (output_dir / "staged-files.json").write_bytes(canonical_json_bytes(staged))


def _run_fixture(
    fixture_id: str,
    *,
    output_root: Path,
    adapter: BlenderSceneRendererAdapter,
    timeout_s: float,
) -> dict[str, Any]:
    output_dir = output_root / fixture_id
    output_dir.mkdir()
    compiled, local_by_object_path = build_fixture_package(fixture_id)
    _stage_inputs(compiled, local_by_object_path, output_dir)
    config = default_quality_config()
    pre = QualityGateResult()
    run_pre_render_gate(package=compiled.package, config=config, result=pre)
    if not pre.passed:
        raise RuntimeError(f"{fixture_id} pre-render gate FAIL")
    bundle = adapter.render(
        compiled.package,
        output_dir,
        timeout_s,
        run_id=f"quality001-{fixture_id}",
    )
    post = QualityGateResult()
    run_post_render_gate(
        package=compiled.package,
        bundle=bundle,
        config=config,
        result=post,
    )
    manifest_hash = bundle_manifest_content_hash(bundle.manifest)
    merged = QualityGateResult()
    merged.checks = [*pre.checks, *post.checks]
    report = merged.build_report(
        config=config,
        scene_spec_snapshot_id=compiled.package.scene_spec_snapshot_id,
        scene_spec_content_hash=compiled.package.scene_spec_content_hash,
        package_content_hash=compiled.package_content_hash,
        renderer_config_hash=bundle.manifest.renderer_config_hash,
        bundle_manifest_hash=manifest_hash,
        compiler_version=compiled.package.compiler_version,
        quality_expectation_version=compiled.package.expected.quality_expectation_version,
    )
    (output_dir / "bundle-manifest.json").write_text(
        bundle_manifest_canonical_json(bundle.manifest), encoding="utf-8"
    )
    (output_dir / "quality-report.json").write_text(
        report.canonical_json(), encoding="utf-8"
    )
    summary = {
        "fixture_id": fixture_id,
        "result": report.result,
        "pre_passed": pre.passed,
        "post_passed": post.passed,
        "package_content_hash": compiled.package_content_hash,
        "renderer_config_hash": bundle.manifest.renderer_config_hash,
        "bundle_manifest_hash": manifest_hash,
        "quality_config_hash": quality_config_hash(config),
        "quality_report_hash": report.content_hash(),
        "health": adapter.healthcheck().model_dump(mode="python"),
        "rendered_furniture_instance_ids": (
            bundle.manifest.rendered_furniture_instance_ids
        ),
        "files": {
            name: {"sha256": ref.sha256, "byte_size": ref.byte_size}
            for name, ref in sorted(bundle.manifest.output_files.items())
        },
        "failures": [
            {
                "check_id": check.check_id,
                "issue_code": check.issue_code,
                "message": check.message,
            }
            for check in report.checks
            if check.status == "fail"
        ],
    }
    (output_dir / "acceptance-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def _default_blender_path() -> Path:
    hint = API_ROOT / ".tools" / "blender" / "RENDER_SPIKE_BLENDER_BIN.txt"
    if hint.is_file():
        return Path(hint.read_text(encoding="utf-8").strip())
    return (
        API_ROOT
        / ".tools"
        / "blender"
        / "4.5.11"
        / "Blender.app"
        / "Contents"
        / "MacOS"
        / "Blender"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--fixture", action="append", choices=ALL_FIXTURES)
    parser.add_argument("--blender", type=Path, default=_default_blender_path())
    parser.add_argument("--timeout-s", type=float, default=300.0)
    args = parser.parse_args()
    fixtures = args.fixture or list(DEFAULT_FIXTURES)
    args.out.mkdir(parents=True, exist_ok=False)
    adapter = BlenderSceneRendererAdapter(blender_path=str(args.blender.resolve()))
    capability = adapter.preflight()
    summaries = [
        _run_fixture(
            fixture_id,
            output_root=args.out,
            adapter=adapter,
            timeout_s=args.timeout_s,
        )
        for fixture_id in fixtures
    ]
    result = {
        "engine_version": capability.engine_version,
        "adapter_version": capability.adapter_version,
        "fixtures": summaries,
        "passed": all(item["result"] == "PASS" for item in summaries),
    }
    (args.out / "summary.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
