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
VALID_OBJ = b"""# license-free triangle
mtllib materials.mtl
v 0.0 0.0 0.0
v 1.0 0.0 0.0
v 0.0 1.0 0.0
f 1 2 3
"""
VALID_OBJ_WITHOUT_MATERIAL = VALID_OBJ.replace(b"mtllib materials.mtl\n", b"")
VALID_MTL = b"""newmtl material
Kd 0.2 0.4 0.8
map_Kd textures/base-color.png
"""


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


def _clear_zip_utf8_flags(source: bytes) -> bytes:
    data = bytearray(source)
    for signature, flag_offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        start = 0
        while (entry_offset := data.find(signature, start)) >= 0:
            offset = entry_offset + flag_offset
            flags = int.from_bytes(data[offset : offset + 2], "little") & ~0x800
            data[offset : offset + 2] = flags.to_bytes(2, "little")
            start = entry_offset + len(signature)
    return bytes(data)


def test_source_request_accepts_fbx_obj_or_model_zip() -> None:
    assert (
        validate_source_upload_request("chair.fbx", "application/octet-stream", 1024)
        == "fbx"
    )
    assert validate_source_upload_request("chair.obj", "model/obj", 1024) == "obj"
    assert validate_source_upload_request("chair.obj", "text/plain", 1024) == "obj"
    assert validate_source_upload_request("chair.zip", "application/zip", 1024) == "zip"

    with pytest.raises(SourceIngestionError, match="只支持 FBX、OBJ 或 ZIP"):
        validate_source_upload_request("chair.glb", "model/gltf-binary", 1024)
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


def test_obj_stream_is_hashed_validated_and_closed() -> None:
    body = ChunkedBytes(VALID_OBJ_WITHOUT_MATERIAL)

    digest = inspect_source_object(
        body,
        expected_byte_size=len(VALID_OBJ_WITHOUT_MATERIAL),
        source_format="obj",
    )

    assert len(digest) == 64
    assert body.closed is True


def test_zip_requires_exactly_one_valid_model_and_safe_paths() -> None:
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
    with pytest.raises(SourceIngestionError, match="只能包含一个 FBX 或 OBJ"):
        inspect_source_object(
            ChunkedBytes(two_fbx), expected_byte_size=len(two_fbx), source_format="zip"
        )

    mixed_models = _zip_bytes(
        {"model.fbx": VALID_BINARY_FBX, "model.obj": VALID_OBJ_WITHOUT_MATERIAL}
    )
    with pytest.raises(SourceIngestionError, match="只能包含一个 FBX 或 OBJ"):
        inspect_source_object(
            ChunkedBytes(mixed_models),
            expected_byte_size=len(mixed_models),
            source_format="zip",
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


def test_obj_zip_validates_and_extracts_mtl_and_local_textures(tmp_path: Path) -> None:
    source = _zip_bytes(
        {
            "chair/model.obj": VALID_OBJ,
            "chair/materials.mtl": VALID_MTL,
            "chair/textures/base-color.png": b"png",
            "chair/readme.txt": b"not extracted",
        }
    )
    assert len(
        inspect_source_object(
            ChunkedBytes(source), expected_byte_size=len(source), source_format="zip"
        )
    ) == 64
    archive_path = tmp_path / "source.zip"
    archive_path.write_bytes(source)
    extracted = tmp_path / "extracted"
    extracted.mkdir()

    obj_path = extract_staged_source_archive(archive_path, extracted)

    assert obj_path == extracted / "chair/model.obj"
    assert (extracted / "chair/materials.mtl").read_bytes() == VALID_MTL
    assert (extracted / "chair/textures/base-color.png").read_bytes() == b"png"
    assert not (extracted / "chair/readme.txt").exists()


def test_obj_zip_ignores_macos_archive_metadata(tmp_path: Path) -> None:
    source = _zip_bytes(
        {
            "chair/model.obj": VALID_OBJ,
            "chair/materials.mtl": VALID_MTL,
            "chair/textures/base-color.png": b"png",
            "__MACOSX/chair/._model.obj": b"apple-double",
            "__MACOSX/chair/._materials.mtl": b"apple-double",
            "chair/.DS_Store": b"finder-metadata",
        }
    )

    assert len(
        inspect_source_object(
            ChunkedBytes(source), expected_byte_size=len(source), source_format="zip"
        )
    ) == 64
    archive_path = tmp_path / "source.zip"
    archive_path.write_bytes(source)
    extracted = tmp_path / "extracted"
    extracted.mkdir()

    obj_path = extract_staged_source_archive(archive_path, extracted)

    assert obj_path == extracted / "chair/model.obj"
    assert not (extracted / "__MACOSX").exists()
    assert not (extracted / "chair/.DS_Store").exists()


def test_obj_zip_recovers_utf8_names_without_zip_language_flag(tmp_path: Path) -> None:
    model_name = "奶油风单人床1.obj"
    material_name = "奶油风单人床1.mtl"
    model = VALID_OBJ.replace(b"materials.mtl", material_name.encode("utf-8"))
    source = _clear_zip_utf8_flags(
        _zip_bytes(
            {
                model_name: model,
                material_name: VALID_MTL,
                "textures/base-color.png": b"png",
            }
        )
    )

    assert len(
        inspect_source_object(
            ChunkedBytes(source), expected_byte_size=len(source), source_format="zip"
        )
    ) == 64
    archive_path = tmp_path / "source.zip"
    archive_path.write_bytes(source)
    extracted = tmp_path / "extracted"
    extracted.mkdir()

    model_path = extract_staged_source_archive(archive_path, extracted)

    assert model_path == extracted / model_name
    assert (extracted / material_name).read_bytes() == VALID_MTL


def test_obj_zip_rejects_unsafe_or_missing_dependencies() -> None:
    unsafe_obj = VALID_OBJ.replace(b"materials.mtl", b"../materials.mtl")
    unsafe = _zip_bytes(
        {
            "chair/model.obj": unsafe_obj,
            "materials.mtl": VALID_MTL,
            "chair/textures/base-color.png": b"png",
        }
    )
    with pytest.raises(SourceIngestionError) as captured:
        inspect_source_object(
            ChunkedBytes(unsafe), expected_byte_size=len(unsafe), source_format="zip"
        )
    assert captured.value.code == "SOURCE_OBJ_REFERENCE_INVALID"

    missing_material = _zip_bytes({"chair/model.obj": VALID_OBJ})
    with pytest.raises(SourceIngestionError) as captured:
        inspect_source_object(
            ChunkedBytes(missing_material),
            expected_byte_size=len(missing_material),
            source_format="zip",
        )
    assert captured.value.code == "SOURCE_OBJ_DEPENDENCY_MISSING"

    case_mismatched_material = _zip_bytes(
        {
            "chair/model.obj": VALID_OBJ,
            "chair/Materials.mtl": VALID_MTL,
            "chair/textures/base-color.png": b"png",
        }
    )
    with pytest.raises(SourceIngestionError) as captured:
        inspect_source_object(
            ChunkedBytes(case_mismatched_material),
            expected_byte_size=len(case_mismatched_material),
            source_format="zip",
        )
    assert captured.value.code == "SOURCE_OBJ_DEPENDENCY_MISSING"

    missing_texture = _zip_bytes(
        {
            "chair/model.obj": VALID_OBJ,
            "chair/materials.mtl": VALID_MTL,
        }
    )
    with pytest.raises(SourceIngestionError) as captured:
        inspect_source_object(
            ChunkedBytes(missing_texture),
            expected_byte_size=len(missing_texture),
            source_format="zip",
        )
    assert captured.value.code == "SOURCE_OBJ_DEPENDENCY_MISSING"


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
    ascii_fbx = b"; FBX 7.7.0 project file\n"
    with pytest.raises(SourceIngestionError, match="Binary FBX 或改用 OBJ"):
        inspect_source_object(
            ChunkedBytes(ascii_fbx),
            expected_byte_size=len(ascii_fbx),
            source_format="fbx",
        )
    with pytest.raises(SourceIngestionError, match="缺少有效的顶点或面"):
        inspect_source_object(
            ChunkedBytes(b"# not an obj\n"),
            expected_byte_size=len(b"# not an obj\n"),
            source_format="obj",
        )
