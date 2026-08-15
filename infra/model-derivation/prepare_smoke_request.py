"""Prepare a real derivation request for the worker-image build smoke."""

from __future__ import annotations

import argparse
import hashlib
import shutil
import zipfile
from pathlib import Path

from app.domains.design_assets.derivation import build_derivation_request, write_derivation_request
from app.domains.design_assets.source_ingestion import extract_staged_source_archive


def main() -> None:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument(
        "--case",
        choices=("fbx", "zip", "obj", "obj-zip"),
        default="fbx",
    )
    arguments = parser.parse_args()
    workspace = arguments.workspace.resolve(strict=True)
    source_fbx = workspace / "source.fbx"
    source_obj = workspace / "source.obj"
    source_mtl = workspace / "source.mtl"
    source_texture = workspace / "source-texture.png"
    request_workspace = workspace
    source_package = source_fbx
    source = source_fbx
    if arguments.case == "zip":
        request_workspace = workspace / "zip-case"
        request_workspace.mkdir(mode=0o700)
        source_package = request_workspace / "source.zip"
        with zipfile.ZipFile(
            source_package, "w", compression=zipfile.ZIP_DEFLATED
        ) as archive:
            archive.write(source_fbx, "model/source.fbx")
        extracted = request_workspace / "extracted"
        extracted.mkdir(mode=0o700)
        source = extract_staged_source_archive(source_package, extracted)
    elif arguments.case == "obj":
        request_workspace = workspace / "obj-case"
        request_workspace.mkdir(mode=0o700)
        source = request_workspace / "source.obj"
        shutil.copyfile(source_obj, source)
        source_package = source
    elif arguments.case == "obj-zip":
        request_workspace = workspace / "obj-zip-case"
        request_workspace.mkdir(mode=0o700)
        source_package = request_workspace / "source.zip"
        with zipfile.ZipFile(
            source_package, "w", compression=zipfile.ZIP_DEFLATED
        ) as archive:
            archive.write(source_obj, "model/source.obj")
            archive.write(source_mtl, "model/source.mtl")
            archive.write(source_texture, "model/source-texture.png")
        extracted = request_workspace / "extracted"
        extracted.mkdir(mode=0o700)
        source = extract_staged_source_archive(source_package, extracted)

    output = request_workspace / "output"
    output.mkdir(mode=0o700)
    request = build_derivation_request(
        job_id=f"image-smoke-{arguments.case}-job",
        tenant_id="image-smoke-tenant",
        design_asset_id="image-smoke-asset",
        design_asset_version_id="image-smoke-version",
        source_content_hash=hashlib.sha256(source_package.read_bytes()).hexdigest(),
        source_file=source,
        output_directory=output,
    )
    write_derivation_request(request_workspace / "request.json", request)


if __name__ == "__main__":
    main()
