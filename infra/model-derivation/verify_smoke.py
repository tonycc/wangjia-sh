"""Run the same server-side artifact gates against the image-build smoke output."""

from __future__ import annotations

import argparse
import hashlib
import math
from pathlib import Path

from app.domains.design_assets.artifact_validation import validate_converter_artifacts
from app.domains.design_assets.derivation import DerivationRequestV1, load_derivation_manifest

EXPECTED_CANONICAL_TEXTURE_EDGE = 4096


def main() -> None:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--compare-request", type=Path)
    parser.add_argument("--require-texture", action="store_true")
    parser.add_argument("--require-mobile-optimization", action="store_true")
    arguments = parser.parse_args()
    request = DerivationRequestV1.model_validate_json(arguments.request.read_bytes())
    manifest, artifacts = load_derivation_manifest(
        Path(request.output_directory),
        expected_profile_hash=request.profile_hash,
        expected_source_hash=request.source_content_hash,
    )
    validated = validate_converter_artifacts(artifacts)
    purposes = {artifact.declaration.purpose for artifact in validated}
    expected = {
        "canonical",
        "plan_2d",
        "preview_lod1",
        "preview_lod2",
        "ai_control",
        "appearance_ref",
    }
    if purposes != expected or manifest.toolchain.runtime != "blender":
        raise RuntimeError("worker image smoke produced an invalid artifact set")
    if request.canonical_frame.up_axis != "+Y" or request.canonical_frame.forward_axis != "+Z":
        raise RuntimeError("worker image smoke used an invalid canonical frame")
    if manifest.canonical_forward_axis != "+Z":
        raise RuntimeError("worker image smoke produced an invalid forward axis")
    if arguments.require_texture:
        canonical = next(
            artifact.declaration
            for artifact in validated
            if artifact.declaration.purpose == "canonical"
        )
        if not canonical.max_texture_edge_px:
            raise RuntimeError("worker image smoke did not preserve the OBJ package texture")
    if arguments.require_mobile_optimization:
        declarations = {
            artifact.declaration.purpose: artifact.declaration
            for artifact in validated
            if artifact.declaration.purpose != "appearance_ref"
        }
        profiles = {
            profile["purpose"]: profile
            for profile in request.profile["artifacts"]
        }
        canonical = declarations["canonical"]
        lod1 = declarations["preview_lod1"]
        lod2 = declarations["preview_lod2"]
        if canonical.max_texture_edge_px != EXPECTED_CANONICAL_TEXTURE_EDGE:
            raise RuntimeError("worker image smoke did not resize the oversized texture")
        if not (
            canonical.material_count > lod1.material_count > lod2.material_count
            and lod1.material_count <= profiles["preview_lod1"]["max_material_count"]
            and lod2.material_count <= profiles["preview_lod2"]["max_material_count"]
        ):
            raise RuntimeError("worker image smoke did not consolidate mobile materials")
    expected_bounds = ((-0.5, 0.0, -0.4), (0.5, 1.0, 0.4))
    actual_bounds = (manifest.canonical_bounds.min_m, manifest.canonical_bounds.max_m)
    if any(
        not math.isclose(actual, expected_value, abs_tol=1e-5)
        for actual_vector, expected_vector in zip(actual_bounds, expected_bounds, strict=True)
        for actual, expected_value in zip(actual_vector, expected_vector, strict=True)
    ):
        raise RuntimeError("worker image smoke produced invalid Y-up canonical bounds")
    if arguments.compare_request is not None:
        comparison_request = DerivationRequestV1.model_validate_json(
            arguments.compare_request.read_bytes()
        )
        _, comparison_artifacts = load_derivation_manifest(
            Path(comparison_request.output_directory),
            expected_profile_hash=comparison_request.profile_hash,
            expected_source_hash=comparison_request.source_content_hash,
        )
        if request.source_content_hash == request.conversion_input_hash:
            raise RuntimeError("ZIP smoke did not preserve separate package and model hashes")
        actual_hashes = _artifact_hashes(validated)
        comparison_hashes = _artifact_hashes(
            validate_converter_artifacts(comparison_artifacts)
        )
        if actual_hashes != comparison_hashes:
            raise RuntimeError("direct FBX and ZIP derivation outputs are not deterministic")


def _artifact_hashes(artifacts) -> dict[tuple[str, str], str]:
    return {
        (artifact.declaration.purpose, artifact.declaration.variant): hashlib.sha256(
            artifact.path.read_bytes()
        ).hexdigest()
        for artifact in artifacts
    }


if __name__ == "__main__":
    main()
