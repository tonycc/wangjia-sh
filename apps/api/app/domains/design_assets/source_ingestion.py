"""Source-package validation for direct design-model uploads (ASSET-MODEL-002)."""

from __future__ import annotations

import hashlib
import stat
import zipfile
from pathlib import PurePosixPath
from tempfile import SpooledTemporaryFile
from typing import BinaryIO, Protocol

from app.domains.design_assets.artifact_profiles import SOURCE_ASSET_PROFILE

SOURCE_UPLOAD_URL_EXPIRES_SECONDS = 15 * 60
MAX_ZIP_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024
MAX_ZIP_COMPRESSION_RATIO = 100
MAX_ZIP_FILE_COUNT = 4096

_FBX_MIME_TYPES = frozenset(
    {
        "application/octet-stream",
        "application/vnd.autodesk.fbx",
        "model/vnd.fbx",
    }
)
_ZIP_MIME_TYPES = frozenset(
    {
        "application/octet-stream",
        "application/zip",
        "application/x-zip-compressed",
    }
)
_FBX_BINARY_HEADER = b"Kaydara FBX Binary  \x00\x1a\x00"


class SourceIngestionError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


class ChunkedBody(Protocol):
    def iter_chunks(self, chunk_size: int = 1024 * 1024): ...

    def close(self) -> None: ...


def validate_source_upload_request(file_name: str, mime_type: str, byte_size: int) -> str:
    normalized_name = file_name.strip()
    if (
        not normalized_name
        or "/" in normalized_name
        or "\\" in normalized_name
        or normalized_name in {".", ".."}
    ):
        raise SourceIngestionError("SOURCE_FILE_NAME_INVALID", "源文件名无效")
    if byte_size <= 0 or byte_size > SOURCE_ASSET_PROFILE.max_byte_size:
        raise SourceIngestionError(
            "SOURCE_FILE_SIZE_INVALID",
            f"源文件必须大于 0 且不超过 {SOURCE_ASSET_PROFILE.max_byte_size} 字节",
        )
    source_format = normalized_name.rsplit(".", 1)[-1].lower() if "." in normalized_name else ""
    if source_format not in SOURCE_ASSET_PROFILE.accepted_extensions:
        raise SourceIngestionError("SOURCE_FORMAT_UNSUPPORTED", "当前只支持 FBX 或 ZIP 源文件")
    normalized_mime = mime_type.split(";", 1)[0].strip().lower()
    allowed_mimes = _FBX_MIME_TYPES if source_format == "fbx" else _ZIP_MIME_TYPES
    if normalized_mime not in allowed_mimes:
        raise SourceIngestionError("SOURCE_MIME_INVALID", "源文件 MIME 与扩展名不匹配")
    return source_format


def inspect_source_object(
    body: ChunkedBody,
    *,
    expected_byte_size: int,
    source_format: str,
) -> str:
    """Stream, hash, and inspect one object without retaining it in API memory."""

    digest = hashlib.sha256()
    total = 0
    try:
        with SpooledTemporaryFile(max_size=8 * 1024 * 1024, mode="w+b") as source_file:
            for chunk in body.iter_chunks(chunk_size=1024 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > expected_byte_size or total > SOURCE_ASSET_PROFILE.max_byte_size:
                    raise SourceIngestionError(
                        "UPLOAD_OBJECT_MISMATCH", "对象内容超过上传意图声明大小"
                    )
                digest.update(chunk)
                source_file.write(chunk)
            if total != expected_byte_size:
                raise SourceIngestionError(
                    "UPLOAD_OBJECT_MISMATCH", "对象实际大小与上传意图不一致"
                )
            source_file.seek(0)
            if source_format == "fbx":
                _validate_fbx_stream(source_file)
            elif source_format == "zip":
                _validate_zip_stream(source_file)
            else:  # defensive: request validation must have rejected this already
                raise SourceIngestionError("SOURCE_FORMAT_UNSUPPORTED", "不支持的源文件格式")
    finally:
        body.close()
    return digest.hexdigest()


def _validate_fbx_stream(source_file: BinaryIO) -> None:
    source_file.seek(0)
    header = source_file.read(256)
    if header.startswith(_FBX_BINARY_HEADER):
        return
    if header.lstrip().startswith(b"; FBX"):
        return
    raise SourceIngestionError("SOURCE_SIGNATURE_INVALID", "FBX 文件签名无效")


def _validate_zip_stream(source_file: BinaryIO) -> None:
    try:
        with zipfile.ZipFile(source_file) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ZIP_FILE_COUNT:
                raise SourceIngestionError(
                    "SOURCE_ARCHIVE_FILE_COUNT_INVALID", "ZIP 文件数量超过安全上限"
                )
            total_uncompressed = 0
            fbx_files: list[zipfile.ZipInfo] = []
            for item in entries:
                normalized = item.filename.replace("\\", "/")
                path = PurePosixPath(normalized)
                unix_mode = item.external_attr >> 16
                if (
                    not normalized
                    or path.is_absolute()
                    or (path.parts and path.parts[0].endswith(":"))
                    or ".." in path.parts
                    or stat.S_ISLNK(unix_mode)
                ):
                    raise SourceIngestionError(
                        "SOURCE_ARCHIVE_UNSAFE_PATH", "ZIP 包含不安全路径或符号链接"
                    )
                if item.is_dir():
                    continue
                total_uncompressed += item.file_size
                if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
                    raise SourceIngestionError(
                        "SOURCE_ARCHIVE_TOO_LARGE", "ZIP 解压后内容超过安全上限"
                    )
                if item.file_size and (
                    item.compress_size <= 0
                    or item.file_size / item.compress_size > MAX_ZIP_COMPRESSION_RATIO
                ):
                    raise SourceIngestionError(
                        "SOURCE_ARCHIVE_RATIO_INVALID", "ZIP 压缩比超过安全上限"
                    )
                if path.suffix.lower() == ".fbx":
                    fbx_files.append(item)
            if len(fbx_files) != SOURCE_ASSET_PROFILE.zip_fbx_file_count:
                raise SourceIngestionError(
                    "SOURCE_ARCHIVE_FBX_COUNT_INVALID", "ZIP 中必须且只能包含一个 FBX"
                )
            with archive.open(fbx_files[0]) as fbx_stream:
                _validate_fbx_stream(fbx_stream)
    except zipfile.BadZipFile as error:
        raise SourceIngestionError("SOURCE_SIGNATURE_INVALID", "ZIP 文件签名无效") from error
    except (RuntimeError, NotImplementedError, OSError) as error:
        raise SourceIngestionError(
            "SOURCE_ARCHIVE_UNREADABLE", "ZIP 内容无法安全读取"
        ) from error
