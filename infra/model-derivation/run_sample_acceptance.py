"""Multi-category sample-set acceptance for ASSET-MODEL-003.

Runs inside the worker image build. For every positive sample this script
converts the source twice, proves byte-identical artifacts, checks the frozen
canonical bounds, applies the full server-side gates, then deletes every local
copy. Negative samples must surface their frozen error code through the same
subprocess boundary. A JSON acceptance report is written for the image build
log before the workspace is removed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image

from app.domains.design_assets.artifact_validation import (
    validate_converter_artifacts,
)
from app.domains.design_assets.derivation import (
    SubprocessDerivationConverter,
    build_derivation_request,
    write_derivation_request,
)
from app.domains.design_assets.source_ingestion import (
    SourceIngestionError,
    extract_staged_source_archive,
)

_SCRIPT_DIRECTORY = Path(__file__).resolve().parent
sys.path.insert(0, str(_SCRIPT_DIRECTORY))

from converter_protocol import EXPECTED_PURPOSES  # noqa: E402
from sample_catalog import SAMPLE_SET_VERSION, SAMPLE_SPECS, SampleSpec  # noqa: E402

ERROR_MARKER = "DERIVATION_ERROR["
_BOUNDS_TOLERANCE = 1e-4


def main() -> None:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument(
        "--only",
        default=None,
        help="comma-separated sample names; defaults to the full catalog",
    )
    arguments = parser.parse_args()
    workspace = arguments.workspace.resolve(strict=True)

    selected = SAMPLE_SPECS
    if arguments.only:
        names = {name.strip() for name in arguments.only.split(",") if name.strip()}
        selected = tuple(spec for spec in SAMPLE_SPECS if spec.name in names)
        missing = names - {spec.name for spec in selected}
        if missing:
            raise RuntimeError(f"unknown sample names: {sorted(missing)}")

    blender = shutil.which("blender")
    if blender is None:
        raise RuntimeError("sample acceptance requires the pinned Blender on PATH")
    converter = SubprocessDerivationConverter(
        command=(
            blender,
            "--background",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "70",
            "--python",
            str(_SCRIPT_DIRECTORY / "convert_fbx.py"),
            "--",
        ),
        timeout_seconds=600,
    )

    report: dict[str, object] = {
        "sample_set_version": SAMPLE_SET_VERSION,
        "recorded_at": datetime.now(UTC).isoformat(),
        "samples": [],
        "summary": {},
    }
    records: list[dict[str, object]] = []
    try:
        for spec in selected:
            records.append(_run_sample(spec, workspace, converter))
        positive = [record for record in records if record["outcome"] == "converted"]
        negative = [record for record in records if record["outcome"] == "rejected"]
        report["samples"] = records
        report["summary"] = {
            "total": len(records),
            "positive": len(positive),
            "negative": len(negative),
            "deterministic": sum(
                1 for record in positive if record["deterministic"] is True
            ),
            "residue_free": sum(
                1 for record in records if record["residue_free"] is True
            ),
        }
        expected_positive = sum(1 for spec in selected if spec.expect_error is None)
        if len(positive) != expected_positive or len(negative) != len(selected) - expected_positive:
            raise RuntimeError("sample acceptance lost a sample outcome")
        if report["summary"]["deterministic"] != len(positive):
            raise RuntimeError("sample acceptance produced non-deterministic artifacts")
        if report["summary"]["residue_free"] != len(records):
            raise RuntimeError("sample acceptance left a local persistent copy")
        if any(not record.get("diagnostic_bounded") for record in negative):
            raise RuntimeError("sample acceptance produced an unbounded diagnostic")
    finally:
        arguments.report.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        arguments.report.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
    summary = report["summary"]
    print(
        "sample acceptance passed: "
        f"{summary['positive']} converted, {summary['negative']} rejected, "
        f"deterministic={summary['deterministic']}, "
        f"residue_free={summary['residue_free']}"
    )


def _run_sample(
    spec: SampleSpec,
    workspace: Path,
    converter: SubprocessDerivationConverter,
) -> dict[str, object]:
    library_directory = workspace / "library" / spec.name
    sample_root = workspace / "runs" / spec.name
    sample_root.mkdir(mode=0o700, parents=True)
    record: dict[str, object] = {
        "name": spec.name,
        "semantic_category": spec.semantic_category,
        "format": spec.format,
        "unit": spec.unit,
        "expect_error": spec.expect_error,
    }
    try:
        if spec.expect_error is not None:
            record.update(_run_negative_sample(spec, library_directory, sample_root, converter))
        else:
            record.update(_run_positive_sample(spec, library_directory, sample_root, converter))
    finally:
        shutil.rmtree(sample_root, ignore_errors=True)
        record["residue_free"] = not sample_root.exists()
    return record


def _run_positive_sample(
    spec: SampleSpec,
    library_directory: Path,
    sample_root: Path,
    converter: SubprocessDerivationConverter,
) -> dict[str, object]:
    manifest_a, artifacts_a = _convert_once(
        spec, library_directory, sample_root / "run-a", converter
    )
    manifest_b, artifacts_b = _convert_once(
        spec, library_directory, sample_root / "run-b", converter
    )

    hashes_a = _artifact_hashes(artifacts_a)
    hashes_b = _artifact_hashes(artifacts_b)
    if hashes_a != hashes_b:
        raise RuntimeError(f"{spec.name}: repeated conversion is not deterministic")
    if manifest_a.canonical_bounds != manifest_b.canonical_bounds:
        raise RuntimeError(f"{spec.name}: canonical bounds drifted between runs")
    if spec.expected_bounds is not None:
        _assert_bounds(spec, manifest_a.canonical_bounds.min_m, manifest_a.canonical_bounds.max_m)

    validated = validate_converter_artifacts(artifacts_a)
    purposes = {artifact.declaration.purpose for artifact in validated}
    if purposes != EXPECTED_PURPOSES:
        raise RuntimeError(f"{spec.name}: unexpected artifact purpose set")
    declarations = {
        artifact.declaration.purpose: artifact.declaration for artifact in validated
    }
    canonical = declarations["canonical"]
    lod1 = declarations["preview_lod1"]
    lod2 = declarations["preview_lod2"]
    if spec.textured:
        if not canonical.max_texture_edge_px:
            raise RuntimeError(f"{spec.name}: textured canonical lost its texture")
        _assert_plan_view_silhouette(spec, artifacts_a)
    if spec.name == "coffee-table-heavy-fbx":
        if not (
            canonical.triangle_count > 50_000
            and lod1.triangle_count <= 50_000
            and lod2.triangle_count <= 15_000
            and lod1.triangle_count > lod2.triangle_count
        ):
            raise RuntimeError(
                f"{spec.name}: LOD budgets were not enforced on the heavy sample"
            )

    return {
        "outcome": "converted",
        "deterministic": True,
        "canonical_bounds": {
            "min_m": list(manifest_a.canonical_bounds.min_m),
            "max_m": list(manifest_a.canonical_bounds.max_m),
        },
        "artifact_hashes": {
            f"{purpose}/{variant}": digest
            for (purpose, variant), digest in sorted(hashes_a.items())
        },
        "canonical_triangle_count": canonical.triangle_count,
        "lod1_triangle_count": lod1.triangle_count,
        "lod2_triangle_count": lod2.triangle_count,
    }


def _run_negative_sample(
    spec: SampleSpec,
    library_directory: Path,
    sample_root: Path,
    converter: SubprocessDerivationConverter,
) -> dict[str, object]:
    if spec.expect_error == "SOURCE_ARCHIVE_MODEL_COUNT_INVALID":
        return _expect_ingestion_failure(spec, library_directory, sample_root)

    run_directory = sample_root / "run"
    run_directory.mkdir(mode=0o700)
    staged_source = _stage_direct_source(spec, library_directory, run_directory)
    source_package = run_directory / "source-package.fbx"
    shutil.copyfile(library_directory / "source.fbx", source_package)
    output = run_directory / "output"
    output.mkdir(mode=0o700)
    request = build_derivation_request(
        job_id=f"s-{spec.name}-neg",
        tenant_id="sample-acceptance",
        design_asset_id="sample-acceptance-asset",
        design_asset_version_id="sample-acceptance-version",
        source_content_hash=_sha256(source_package),
        source_file=staged_source,
        output_directory=output,
    )
    request_path = write_derivation_request(run_directory / "request.json", request)
    try:
        converter.convert(
            request_path=request_path,
            request=request,
            workspace=run_directory,
        )
    except Exception as error:
        code = getattr(error, "code", None)
        if code != spec.expect_error:
            raise RuntimeError(
                f"{spec.name}: expected {spec.expect_error}, got {code or type(error).__name__}"
            ) from error
        message = str(error)
        if "Traceback" in message:
            raise RuntimeError(f"{spec.name}: diagnostic leaked a traceback") from error
        record = {
            "outcome": "rejected",
            "error_code": code,
            "diagnostic_bounded": len(message) <= 1200,
        }
        if not record["diagnostic_bounded"]:
            raise RuntimeError(f"{spec.name}: diagnostic message is not bounded") from error
        return record
    raise RuntimeError(f"{spec.name}: negative sample unexpectedly converted")


def _expect_ingestion_failure(
    spec: SampleSpec,
    library_directory: Path,
    sample_root: Path,
) -> dict[str, object]:
    archive_path = sample_root / "source.zip"
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.write(library_directory / "source.obj", "model/source.obj")
        archive.write(library_directory / "source.mtl", "model/source.mtl")
        archive.write(library_directory / "extra.fbx", "model/extra.fbx")
    extraction = sample_root / "extracted"
    extraction.mkdir(mode=0o700)
    try:
        extract_staged_source_archive(archive_path, extraction)
    except SourceIngestionError as error:
        if error.code != spec.expect_error:
            raise RuntimeError(
                f"{spec.name}: expected {spec.expect_error}, got {error.code}"
            ) from error
        if len(error.message) > 1200:
            raise RuntimeError(
                f"{spec.name}: diagnostic message is not bounded"
            ) from error
        return {
            "outcome": "rejected",
            "error_code": error.code,
            "diagnostic_bounded": True,
        }
    raise RuntimeError(f"{spec.name}: multi-model ZIP was unexpectedly admitted")


def _convert_once(
    spec: SampleSpec,
    library_directory: Path,
    run_directory: Path,
    converter: SubprocessDerivationConverter,
) -> tuple[object, tuple]:
    run_directory.mkdir(mode=0o700, parents=True)
    if spec.format in {"zip-fbx", "zip-obj"}:
        source_package = run_directory / "source.zip"
        _write_sample_zip(spec, library_directory, source_package)
        extracted = run_directory / "extracted"
        extracted.mkdir(mode=0o700)
        staged_source = extract_staged_source_archive(source_package, extracted)
    else:
        staged_source = _stage_direct_source(spec, library_directory, run_directory)
        source_package = staged_source

    # The request file must live directly under the converter workspace root:
    # ``SubprocessDerivationConverter`` resolves it relative to that root.
    output = run_directory / "output"
    output.mkdir(mode=0o700)
    request = build_derivation_request(
        job_id=f"s-{spec.name}-{run_directory.name}",
        tenant_id="sample-acceptance",
        design_asset_id="sample-acceptance-asset",
        design_asset_version_id="sample-acceptance-version",
        source_content_hash=_sha256(source_package),
        source_file=staged_source,
        output_directory=output,
    )
    request_path = write_derivation_request(run_directory / "request.json", request)
    try:
        return converter.convert(
            request_path=request_path,
            request=request,
            workspace=run_directory,
        )
    except Exception as error:
        code = getattr(error, "code", type(error).__name__)
        raise RuntimeError(f"{spec.name}: conversion failed with {code}: {error}") from error


def _stage_direct_source(spec: SampleSpec, library_directory: Path, run_directory: Path) -> Path:
    suffix = "obj" if spec.format in {"obj", "zip-obj"} else "fbx"
    candidate = library_directory / f"source.{suffix}"
    staged = run_directory / f"staged-source.{suffix}"
    shutil.copyfile(candidate, staged)
    return staged


def _write_sample_zip(spec: SampleSpec, library_directory: Path, archive_path: Path) -> None:
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        if spec.format == "zip-fbx":
            archive.write(library_directory / "source.fbx", "model/source.fbx")
            return
        archive.write(library_directory / "source.obj", "model/source.obj")
        archive.write(library_directory / "source.mtl", "model/source.mtl")
        texture = library_directory / "source-texture.png"
        if texture.is_file():
            archive.write(texture, "model/source-texture.png")


def _artifact_hashes(artifacts: tuple) -> dict[tuple[str, str], str]:
    return {
        (artifact.declaration.purpose, artifact.declaration.variant): _sha256(artifact.path)
        for artifact in artifacts
    }


def _assert_bounds(
    spec: SampleSpec,
    minimum: tuple[float, float, float],
    maximum: tuple[float, float, float],
) -> None:
    expected_minimum, expected_maximum = spec.expected_bounds
    for actual_vector, expected_vector in (
        (minimum, expected_minimum),
        (maximum, expected_maximum),
    ):
        for actual, expected in zip(actual_vector, expected_vector, strict=True):
            if not math.isclose(actual, expected, abs_tol=_BOUNDS_TOLERANCE):
                raise RuntimeError(
                    f"{spec.name}: canonical bounds {actual_vector} != {expected_vector}"
                )


def _assert_plan_view_silhouette(spec: SampleSpec, artifacts: tuple) -> None:
    plan = next(
        artifact for artifact in artifacts if artifact.declaration.purpose == "plan_2d"
    )
    with Image.open(plan.path) as image:
        minimum, maximum = image.getchannel("A").getextrema()
    if minimum >= 255 or maximum <= 0:
        raise RuntimeError(f"{spec.name}: plan_2d lost its top-view silhouette")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


if __name__ == "__main__":
    main()
