import io
import stat
import zipfile
from pathlib import Path

import pytest

from app.domains.design_assets.source_ingestion import (
    MAX_ZIP_FILE_COUNT,
    SourceIngestionError,
    extract_staged_source_archive,
    inspect_source_object,
    validate_source_upload_request,
)

VALID_BINARY_FBX = b"Kaydara FBX Binary  \x00\x1a\x00" + b"\x01\x02\x03\x04"


class ChunkedBytes:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.closed = False

    def iter_chunks(self, chunk_size: int = 1024 * 1024):
        for offset in range(0, len(self.data), max(1, chunk_size // 2)):
            yield self.data[offset : offset + max(1, chunk_size // 2)]

    def close(self) -> None:
        self.closed = True


def _zip_bytes(entries: dict[str, bytes]) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return output.getvalue()


def test_source_request_accepts_only_fbx_or_single_fbx_zip() -> None:
    assert (
        validate_source_upload_request("chair.fbx", "application/octet-stream", 1024)
        == "fbx"
    )
    assert validate_source_upload_request("chair.zip", "application/zip", 1024) == "zip"

    with pytest.raises(SourceIngestionError, match="只支持 FBX 或 ZIP"):
        validate_source_upload_request("chair.obj", "application/octet-stream", 1024)
    with pytest.raises(SourceIngestionError, match="源文件名无效"):
        validate_source_upload_request("../chair.fbx", "application/octet-stream", 1024)


def test_fbx_stream_is_hashed_validated_and_closed() -> None:
    body = ChunkedBytes(VALID_BINARY_FBX)

    digest = inspect_source_object(
        body,
        expected_byte_size=len(VALID_BINARY_FBX),
        source_format="fbx",
    )

    assert len(digest) == 64
    assert body.closed is True


def test_zip_requires_exactly_one_valid_fbx_and_safe_paths() -> None:
    valid_zip = _zip_bytes(
        {
            "chair/model.fbx": VALID_BINARY_FBX,
            "chair/textures/base-color.png": b"png",
        }
    )
    body = ChunkedBytes(valid_zip)
    assert len(
        inspect_source_object(body, expected_byte_size=len(valid_zip), source_format="zip")
    ) == 64

    two_fbx = _zip_bytes({"a.fbx": VALID_BINARY_FBX, "b.fbx": VALID_BINARY_FBX})
    with pytest.raises(SourceIngestionError, match="只能包含一个 FBX"):
        inspect_source_object(
            ChunkedBytes(two_fbx), expected_byte_size=len(two_fbx), source_format="zip"
        )

    for unsafe_name in ("../escape.fbx", "/absolute.fbx", "C:/windows.fbx"):
        unsafe_zip = _zip_bytes({unsafe_name: VALID_BINARY_FBX})
        with pytest.raises(SourceIngestionError, match="不安全路径"):
            inspect_source_object(
                ChunkedBytes(unsafe_zip),
                expected_byte_size=len(unsafe_zip),
                source_format="zip",
            )

    symlink_zip = io.BytesIO()
    with zipfile.ZipFile(symlink_zip, "w") as archive:
        symlink = zipfile.ZipInfo("linked-model.fbx")
        symlink.create_system = 3
        symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(symlink, b"model.fbx")
    symlink_bytes = symlink_zip.getvalue()
    with pytest.raises(SourceIngestionError, match="符号链接"):
        inspect_source_object(
            ChunkedBytes(symlink_bytes),
            expected_byte_size=len(symlink_bytes),
            source_format="zip",
        )


def test_zip_rejects_excessive_entry_count() -> None:
    entries = {f"textures/{index}.png": b"" for index in range(MAX_ZIP_FILE_COUNT)}
    entries["model.fbx"] = VALID_BINARY_FBX
    oversized_catalog = _zip_bytes(entries)

    with pytest.raises(SourceIngestionError, match="文件数量超过安全上限"):
        inspect_source_object(
            ChunkedBytes(oversized_catalog),
            expected_byte_size=len(oversized_catalog),
            source_format="zip",
        )


def test_worker_extracts_only_fbx_and_supported_local_textures(tmp_path: Path) -> None:
    archive_path = tmp_path / "source.zip"
    archive_path.write_bytes(
        _zip_bytes(
            {
                "chair/model.fbx": VALID_BINARY_FBX,
                "chair/textures/base-color.png": b"png",
                "chair/readme.txt": b"not needed by the converter",
                "chair/bootstrap.py": b"must never be materialized",
            }
        )
    )
    extracted = tmp_path / "extracted"
    extracted.mkdir()

    fbx_path = extract_staged_source_archive(archive_path, extracted)

    assert fbx_path == extracted / "chair/model.fbx"
    assert fbx_path.read_bytes() == VALID_BINARY_FBX
    assert (extracted / "chair/textures/base-color.png").read_bytes() == b"png"
    assert not (extracted / "chair/readme.txt").exists()
    assert not (extracted / "chair/bootstrap.py").exists()


def test_worker_rejects_case_colliding_archive_paths(tmp_path: Path) -> None:
    archive_path = tmp_path / "source.zip"
    archive_path.write_bytes(
        _zip_bytes(
            {
                "chair/model.fbx": VALID_BINARY_FBX,
                "chair/Texture.png": b"one",
                "chair/texture.png": b"two",
            }
        )
    )
    extracted = tmp_path / "extracted"
    extracted.mkdir()

    with pytest.raises(SourceIngestionError) as captured:
        extract_staged_source_archive(archive_path, extracted)

    assert captured.value.code == "SOURCE_ARCHIVE_UNSAFE_PATH"


def test_source_stream_rejects_size_or_signature_mismatch() -> None:
    with pytest.raises(SourceIngestionError, match="实际大小"):
        inspect_source_object(
            ChunkedBytes(VALID_BINARY_FBX),
            expected_byte_size=len(VALID_BINARY_FBX) + 1,
            source_format="fbx",
        )
    with pytest.raises(SourceIngestionError, match="FBX 文件签名无效"):
        inspect_source_object(
            ChunkedBytes(b"not-an-fbx"),
            expected_byte_size=len(b"not-an-fbx"),
            source_format="fbx",
        )
