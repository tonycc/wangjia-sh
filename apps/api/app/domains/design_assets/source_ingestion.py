"""Source-package validation for direct design-model uploads (ASSET-MODEL-002)."""

from __future__ import annotations

import hashlib
import shlex
import stat
import zipfile
from pathlib import Path, PurePosixPath
from tempfile import SpooledTemporaryFile
from typing import BinaryIO, Protocol

from app.domains.design_assets.artifact_profiles import SOURCE_ASSET_PROFILE

SOURCE_UPLOAD_URL_EXPIRES_SECONDS = 15 * 60
MAX_ZIP_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024
MAX_ZIP_COMPRESSION_RATIO = 100
MAX_ZIP_FILE_COUNT = 4096
ZIP_EXTRACTION_CHUNK_SIZE = 1024 * 1024
MAX_OBJ_LINE_BYTES = 1024 * 1024

_MODEL_EXTENSIONS = frozenset({".fbx", ".obj"})
_TEXTURE_EXTENSIONS = frozenset(
    {".bmp", ".exr", ".hdr", ".jpeg", ".jpg", ".png", ".tga", ".tif", ".tiff", ".webp"}
)

_EXTRACTED_ASSET_EXTENSIONS = frozenset(
    {
        ".fbx",
        ".obj",
        ".mtl",
        *_TEXTURE_EXTENSIONS,
    }
)

_FBX_MIME_TYPES = frozenset(
    {
        "application/octet-stream",
        "application/vnd.autodesk.fbx",
        "model/vnd.fbx",
    }
)
_OBJ_MIME_TYPES = frozenset(
    {
        "application/octet-stream",
        "model/obj",
        "text/plain",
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
_MTL_TEXTURE_DIRECTIVES = frozenset(
    {
        "bump",
        "decal",
        "disp",
        "map_bump",
        "map_d",
        "map_ka",
        "map_kd",
        "map_ke",
        "map_ks",
        "map_ns",
        "norm",
        "refl",
    }
)
_MTL_FIXED_OPTION_ARITY = {
    "-blendu": 1,
    "-blendv": 1,
    "-boost": 1,
    "-bm": 1,
    "-cc": 1,
    "-clamp": 1,
    "-imfchan": 1,
    "-mm": 2,
    "-texres": 1,
    "-type": 1,
}
_MTL_VECTOR_OPTIONS = frozenset({"-o", "-s", "-t"})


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
        raise SourceIngestionError(
            "SOURCE_FORMAT_UNSUPPORTED", "当前只支持 FBX、OBJ 或 ZIP 源文件"
        )
    normalized_mime = mime_type.split(";", 1)[0].strip().lower()
    allowed_mimes = {
        "fbx": _FBX_MIME_TYPES,
        "obj": _OBJ_MIME_TYPES,
        "zip": _ZIP_MIME_TYPES,
    }[source_format]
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
            elif source_format == "obj":
                _validate_obj_stream(source_file)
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
        raise SourceIngestionError(
            "SOURCE_FBX_ASCII_UNSUPPORTED",
            "ASCII FBX 暂不支持，请导出 Binary FBX 或改用 OBJ",
        )
    raise SourceIngestionError("SOURCE_SIGNATURE_INVALID", "FBX 文件签名无效")


def _validate_obj_stream(source_file: BinaryIO) -> tuple[PurePosixPath, ...]:
    vertex_count = 0
    face_count = 0
    material_references: list[PurePosixPath] = []
    for directive, payload in _iter_text_directives(source_file, label="OBJ"):
        if directive == "v":
            vertex_count += 1
        elif directive == "f":
            face_count += 1
        elif directive == "mtllib":
            material_references.extend(
                _parse_reference_list(payload, allowed_extensions=frozenset({".mtl"}))
            )
        elif directive in {"call", "csh"}:
            raise SourceIngestionError(
                "SOURCE_OBJ_REFERENCE_INVALID", "OBJ 不允许执行或引用外部命令"
            )
    if vertex_count < 3 or face_count < 1:
        raise SourceIngestionError(
            "SOURCE_SIGNATURE_INVALID", "OBJ 文件缺少有效的顶点或面数据"
        )
    return tuple(material_references)


def _validate_zip_stream(source_file: BinaryIO) -> None:
    try:
        with zipfile.ZipFile(source_file) as archive:
            entries, model_files = _validated_zip_entries(archive)
            model = model_files[0]
            model_path = next(path for item, path in entries if item == model)
            with archive.open(model) as model_stream:
                if model_path.suffix.lower() == ".fbx":
                    _validate_fbx_stream(model_stream)
                else:
                    material_references = _validate_obj_stream(model_stream)
                    _validate_obj_archive_dependencies(
                        archive,
                        entries,
                        model_path=model_path,
                        material_references=material_references,
                    )
    except zipfile.BadZipFile as error:
        raise SourceIngestionError("SOURCE_SIGNATURE_INVALID", "ZIP 文件签名无效") from error
    except (RuntimeError, NotImplementedError, OSError) as error:
        raise SourceIngestionError(
            "SOURCE_ARCHIVE_UNREADABLE", "ZIP 内容无法安全读取"
        ) from error


def validate_staged_fbx(path: Path) -> None:
    """Re-check a worker-local FBX before passing it to the converter."""

    try:
        with path.open("rb") as source_file:
            _validate_fbx_stream(source_file)
    except OSError as error:
        raise SourceIngestionError("SOURCE_UNREADABLE", "FBX 源文件无法读取") from error


def validate_staged_obj(path: Path, *, package_root: Path | None = None) -> None:
    """Re-check a worker-local OBJ and its optional package dependencies."""

    try:
        with path.open("rb") as source_file:
            material_references = _validate_obj_stream(source_file)
        if package_root is not None:
            _validate_obj_filesystem_dependencies(
                path,
                package_root=package_root,
                material_references=material_references,
            )
    except SourceIngestionError:
        raise
    except OSError as error:
        raise SourceIngestionError("SOURCE_UNREADABLE", "OBJ 源文件无法读取") from error


def extract_staged_source_archive(archive_path: Path, destination: Path) -> Path:
    """Safely expand an admitted ZIP and return its single local model path.

    Only FBX/OBJ, MTL, and supported local image textures are materialized. Every
    byte is copied through bounded counters instead of ``extractall``.
    """

    destination_root = destination.resolve(strict=True)
    try:
        with zipfile.ZipFile(archive_path) as archive:
            entries, model_files = _validated_zip_entries(archive)
            model_file = model_files[0]
            extracted_model: Path | None = None
            total_written = 0
            for item, relative in entries:
                if item.is_dir() or relative.suffix.lower() not in _EXTRACTED_ASSET_EXTENSIONS:
                    continue
                target = destination_root.joinpath(*relative.parts)
                resolved_target = target.resolve(strict=False)
                if not resolved_target.is_relative_to(destination_root):
                    raise SourceIngestionError(
                        "SOURCE_ARCHIVE_UNSAFE_PATH", "ZIP 解压路径越界"
                    )
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                item_written = 0
                with archive.open(item) as source, target.open("xb") as output:
                    while chunk := source.read(ZIP_EXTRACTION_CHUNK_SIZE):
                        item_written += len(chunk)
                        total_written += len(chunk)
                        if (
                            item_written > item.file_size
                            or total_written > MAX_ZIP_UNCOMPRESSED_BYTES
                        ):
                            raise SourceIngestionError(
                                "SOURCE_ARCHIVE_TOO_LARGE", "ZIP 解压后内容超过安全上限"
                            )
                        output.write(chunk)
                if item_written != item.file_size:
                    raise SourceIngestionError(
                        "SOURCE_ARCHIVE_UNREADABLE", "ZIP 条目实际大小不匹配"
                    )
                if item == model_file:
                    extracted_model = target
            if extracted_model is None:
                raise SourceIngestionError(
                    "SOURCE_ARCHIVE_MODEL_COUNT_INVALID",
                    "ZIP 中必须且只能包含一个 FBX 或 OBJ",
                )
            if extracted_model.suffix.lower() == ".fbx":
                validate_staged_fbx(extracted_model)
            else:
                validate_staged_obj(extracted_model, package_root=destination_root)
            return extracted_model
    except zipfile.BadZipFile as error:
        raise SourceIngestionError("SOURCE_SIGNATURE_INVALID", "ZIP 文件签名无效") from error
    except (RuntimeError, NotImplementedError, OSError) as error:
        raise SourceIngestionError(
            "SOURCE_ARCHIVE_UNREADABLE", "ZIP 内容无法安全读取"
        ) from error


def _validated_zip_entries(
    archive: zipfile.ZipFile,
) -> tuple[list[tuple[zipfile.ZipInfo, PurePosixPath]], list[zipfile.ZipInfo]]:
    raw_entries = archive.infolist()
    if len(raw_entries) > MAX_ZIP_FILE_COUNT:
        raise SourceIngestionError(
            "SOURCE_ARCHIVE_FILE_COUNT_INVALID", "ZIP 文件数量超过安全上限"
        )
    total_uncompressed = 0
    model_files: list[zipfile.ZipInfo] = []
    entries: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
    normalized_names: set[str] = set()
    for item in raw_entries:
        normalized = _decode_zip_entry_name(item).replace("\\", "/")
        path = PurePosixPath(normalized)
        unix_mode = item.external_attr >> 16
        file_type = stat.S_IFMT(unix_mode)
        if (
            not normalized
            or path.is_absolute()
            or (path.parts and path.parts[0].endswith(":"))
            or ".." in path.parts
            or stat.S_ISLNK(unix_mode)
            or (file_type and not (stat.S_ISREG(unix_mode) or stat.S_ISDIR(unix_mode)))
            or item.flag_bits & 0x1
        ):
            raise SourceIngestionError(
                "SOURCE_ARCHIVE_UNSAFE_PATH",
                "ZIP 包含不安全路径、符号链接、加密条目或特殊文件",
            )
        normalized_key = str(path).casefold()
        if normalized_key in normalized_names:
            raise SourceIngestionError(
                "SOURCE_ARCHIVE_UNSAFE_PATH", "ZIP 包含重复或大小写冲突路径"
            )
        normalized_names.add(normalized_key)
        ignored_metadata = _is_ignored_archive_metadata(path)
        if item.is_dir():
            if not ignored_metadata:
                entries.append((item, path))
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
        if ignored_metadata:
            continue
        entries.append((item, path))
        if path.suffix.lower() in _MODEL_EXTENSIONS:
            model_files.append(item)
    if len(model_files) != SOURCE_ASSET_PROFILE.zip_model_file_count:
        raise SourceIngestionError(
            "SOURCE_ARCHIVE_MODEL_COUNT_INVALID",
            "ZIP 中必须且只能包含一个 FBX 或 OBJ",
        )
    return entries, model_files


def _decode_zip_entry_name(item: zipfile.ZipInfo) -> str:
    """Recover UTF-8 names emitted without the ZIP UTF-8 flag by some tools."""

    if item.flag_bits & 0x800 or item.filename.isascii():
        return item.filename
    try:
        return item.filename.encode("cp437").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return item.filename


def _is_ignored_archive_metadata(path: PurePosixPath) -> bool:
    """Ignore harmless files added by macOS without weakening archive limits."""

    folded_parts = tuple(part.casefold() for part in path.parts)
    file_name = path.name.casefold()
    return (
        "__macosx" in folded_parts
        or file_name == ".ds_store"
        or file_name.startswith("._")
    )


def _iter_text_directives(
    source_file: BinaryIO,
    *,
    label: str,
):
    source_file.seek(0)
    while True:
        raw_line = source_file.readline(MAX_OBJ_LINE_BYTES + 1)
        if not raw_line:
            return
        if len(raw_line) > MAX_OBJ_LINE_BYTES:
            raise SourceIngestionError(
                "SOURCE_SIGNATURE_INVALID", f"{label} 文件包含超长文本行"
            )
        if b"\x00" in raw_line:
            raise SourceIngestionError(
                "SOURCE_SIGNATURE_INVALID", f"{label} 文件包含非法二进制内容"
            )
        stripped = raw_line.strip()
        if not stripped or stripped.startswith(b"#"):
            continue
        parts = stripped.split(maxsplit=1)
        try:
            directive = parts[0].decode("ascii").lower()
        except UnicodeDecodeError:
            continue
        yield directive, parts[1] if len(parts) == 2 else b""


def _parse_reference_list(
    payload: bytes,
    *,
    allowed_extensions: frozenset[str],
) -> tuple[PurePosixPath, ...]:
    text = _decode_reference_payload(payload)
    try:
        tokens = shlex.split(text.replace("\\", "/"), comments=False, posix=True)
    except ValueError as error:
        raise SourceIngestionError(
            "SOURCE_OBJ_REFERENCE_INVALID", "OBJ/MTL 文件引用语法无效"
        ) from error
    if not tokens:
        raise SourceIngestionError(
            "SOURCE_OBJ_REFERENCE_INVALID", "OBJ/MTL 文件引用不能为空"
        )
    return tuple(
        _safe_relative_reference(token, allowed_extensions=allowed_extensions)
        for token in tokens
    )


def _parse_mtl_texture_reference(payload: bytes) -> PurePosixPath:
    text = _decode_reference_payload(payload)
    try:
        tokens = shlex.split(text.replace("\\", "/"), comments=False, posix=True)
    except ValueError as error:
        raise SourceIngestionError(
            "SOURCE_OBJ_REFERENCE_INVALID", "MTL 贴图引用语法无效"
        ) from error
    index = 0
    while index < len(tokens) and tokens[index].startswith("-"):
        option = tokens[index].lower()
        index += 1
        if option in _MTL_VECTOR_OPTIONS:
            consumed = 0
            while index < len(tokens) and consumed < 3 and _is_number(tokens[index]):
                index += 1
                consumed += 1
            if consumed == 0:
                raise SourceIngestionError(
                    "SOURCE_OBJ_REFERENCE_INVALID", f"MTL 选项 {option} 缺少参数"
                )
            continue
        arity = _MTL_FIXED_OPTION_ARITY.get(option)
        if arity is None or index + arity > len(tokens):
            raise SourceIngestionError(
                "SOURCE_OBJ_REFERENCE_INVALID", f"MTL 选项 {option} 不受支持"
            )
        index += arity
    if index >= len(tokens):
        raise SourceIngestionError(
            "SOURCE_OBJ_REFERENCE_INVALID", "MTL 贴图引用不能为空"
        )
    return _safe_relative_reference(
        " ".join(tokens[index:]),
        allowed_extensions=_TEXTURE_EXTENSIONS,
    )


def _validate_mtl_stream(source_file: BinaryIO) -> tuple[PurePosixPath, ...]:
    references: list[PurePosixPath] = []
    for directive, payload in _iter_text_directives(source_file, label="MTL"):
        if directive in _MTL_TEXTURE_DIRECTIVES:
            references.append(_parse_mtl_texture_reference(payload))
    return tuple(references)


def _safe_relative_reference(
    value: str,
    *,
    allowed_extensions: frozenset[str],
) -> PurePosixPath:
    normalized = value.strip().replace("\\", "/")
    path = PurePosixPath(normalized)
    if (
        not normalized
        or normalized.startswith(("/", "~"))
        or "://" in normalized
        or any(ord(character) < 32 for character in normalized)
        or path.is_absolute()
        or ".." in path.parts
        or (path.parts and path.parts[0].endswith(":"))
        or path.suffix.lower() not in allowed_extensions
    ):
        raise SourceIngestionError(
            "SOURCE_OBJ_REFERENCE_INVALID", "OBJ/MTL 只能引用包内相对路径"
        )
    return path


def _validate_obj_archive_dependencies(
    archive: zipfile.ZipFile,
    entries: list[tuple[zipfile.ZipInfo, PurePosixPath]],
    *,
    model_path: PurePosixPath,
    material_references: tuple[PurePosixPath, ...],
) -> None:
    files = {
        str(path): (item, path)
        for item, path in entries
        if not item.is_dir()
    }
    for material_reference in material_references:
        material_key = str(model_path.parent / material_reference)
        material_entry = files.get(material_key)
        if material_entry is None:
            raise SourceIngestionError(
                "SOURCE_OBJ_DEPENDENCY_MISSING", "OBJ 引用的 MTL 不在 ZIP 内"
            )
        material_info, material_path = material_entry
        with archive.open(material_info) as material_stream:
            texture_references = _validate_mtl_stream(material_stream)
        for texture_reference in texture_references:
            texture_key = str(material_path.parent / texture_reference)
            if texture_key not in files:
                raise SourceIngestionError(
                    "SOURCE_OBJ_DEPENDENCY_MISSING", "MTL 引用的贴图不在 ZIP 内"
                )


def _validate_obj_filesystem_dependencies(
    model_path: Path,
    *,
    package_root: Path,
    material_references: tuple[PurePosixPath, ...],
) -> None:
    root = package_root.resolve(strict=True)
    files = {
        str(path.relative_to(root).as_posix()): path
        for path in root.rglob("*")
        if path.is_file() and not path.is_symlink()
    }
    model_relative = PurePosixPath(model_path.relative_to(root).as_posix())
    for material_reference in material_references:
        material_key = str(model_relative.parent / material_reference)
        material_path = files.get(material_key)
        if material_path is None:
            raise SourceIngestionError(
                "SOURCE_OBJ_DEPENDENCY_MISSING", "OBJ 引用的 MTL 不在 ZIP 内"
            )
        with material_path.open("rb") as material_stream:
            texture_references = _validate_mtl_stream(material_stream)
        material_relative = PurePosixPath(material_path.relative_to(root).as_posix())
        for texture_reference in texture_references:
            texture_key = str(material_relative.parent / texture_reference)
            if texture_key not in files:
                raise SourceIngestionError(
                    "SOURCE_OBJ_DEPENDENCY_MISSING", "MTL 引用的贴图不在 ZIP 内"
                )


def _decode_reference_payload(payload: bytes) -> str:
    try:
        return payload.decode("utf-8")
    except UnicodeDecodeError as error:
        raise SourceIngestionError(
            "SOURCE_OBJ_REFERENCE_INVALID", "OBJ/MTL 文件引用必须使用 UTF-8"
        ) from error


def _is_number(value: str) -> bool:
    try:
        float(value)
    except ValueError:
        return False
    return True
