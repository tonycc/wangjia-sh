#!/usr/bin/env python3
"""从本地下载的 Sketchfab GLB 抽取贴图并激活 PbrMaterialAsset。

默认处理 Downloads 中的地板/墙面/天花三件套；上传到对象存储后激活。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.storage import build_storage  # noqa: E402
from app.core.tenancy import DEFAULT_TENANT_ID  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.domains.design_assets import constants as C  # noqa: E402
from app.domains.design_assets.integrity import pbr_material_integrity_issue  # noqa: E402
from app.domains.design_assets.models import PbrMaterialAsset  # noqa: E402
from app.domains.design_assets.schemas import PbrMaterialAssetCreate  # noqa: E402
from app.domains.design_assets.service import DesignAssetCatalogService  # noqa: E402

DEFAULT_PACK: list[dict[str, object]] = [
    {
        "code": "skfb_wooden_floor",
        "semantic_category": "floor",
        "glb": "wooden_floor.glb",
        "physical_width_mm": 2000.0,
        "physical_height_mm": 2000.0,
    },
    {
        "code": "skfb_plaster_wall_seamless",
        "semantic_category": "wall",
        "glb": "plaster_wall_seamless.glb",
        "physical_width_mm": 2000.0,
        "physical_height_mm": 2000.0,
    },
    {
        "code": "skfb_white_latex_wall",
        "name": "白色乳胶漆墙面",
        "semantic_category": "wall",
        "glb": "white_plaster_ceiling.glb",
        "physical_width_mm": 2000.0,
        "physical_height_mm": 2000.0,
        "render_params_overrides": {
            "surface_preset": "white_latex",
            "base_color_factor": [0.92, 0.92, 0.90, 1.0],
            "metallic_factor": 0.0,
            "roughness_factor": 0.72,
        },
    },
    {
        "code": "skfb_white_plaster_ceiling",
        "semantic_category": "ceiling",
        "glb": "white_plaster_ceiling.glb",
        "physical_width_mm": 2000.0,
        "physical_height_mm": 2000.0,
    },
]


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _parse_glb(path: Path) -> tuple[dict, bytes | None]:
    data = path.read_bytes()
    if data[0:4] != b"glTF":
        raise ValueError(f"not a GLB: {path}")
    offset = 12
    chunk_len, chunk_type = struct.unpack_from("<I4s", data, offset)
    offset += 8
    if chunk_type != b"JSON":
        raise ValueError("first chunk is not JSON")
    meta = json.loads(data[offset : offset + chunk_len])
    offset += chunk_len
    bin_blob: bytes | None = None
    if offset + 8 <= len(data):
        blen, btype = struct.unpack_from("<I4s", data, offset)
        offset += 8
        if btype == b"BIN\x00":
            bin_blob = data[offset : offset + blen]
    return meta, bin_blob


def _image_bytes(meta: dict, bin_blob: bytes | None, image_index: int) -> tuple[bytes, str]:
    img = meta["images"][image_index]
    mime = img.get("mimeType") or "application/octet-stream"
    if "bufferView" in img:
        if bin_blob is None:
            raise ValueError("missing BIN chunk for embedded image")
        bv = meta["bufferViews"][img["bufferView"]]
        start = int(bv.get("byteOffset") or 0)
        length = int(bv["byteLength"])
        return bin_blob[start : start + length], mime
    uri = img.get("uri")
    if isinstance(uri, str) and uri.startswith("data:"):
        import base64

        header, b64 = uri.split(",", 1)
        return base64.b64decode(b64), mime
    raise ValueError(f"unsupported image encoding at index {image_index}")


def _ext_for_mime(mime: str) -> str:
    if mime.endswith("png") or mime == "image/png":
        return "png"
    if mime.endswith("jpeg") or mime.endswith("jpg") or mime == "image/jpeg":
        return "jpg"
    if mime.endswith("webp"):
        return "webp"
    return "bin"


def extract_material_maps(
    glb_path: Path,
    out_dir: Path,
    *,
    storage=None,
    tenant_id: str = DEFAULT_TENANT_ID,
) -> dict[str, str | None]:
    """返回各贴图的对象存储路径；metallic-roughness 打包图同时挂到 roughness/metallic。

    If storage is provided, uploads textures to object storage and returns relative paths.
    Otherwise, saves to local cache and returns file:// URIs (for development only).
    """
    meta, bin_blob = _parse_glb(glb_path)
    mats = meta.get("materials") or []
    if not mats:
        raise ValueError(f"no materials in {glb_path}")
    mat = mats[0]
    pbr = mat.get("pbrMetallicRoughness") or {}
    out_dir.mkdir(parents=True, exist_ok=True)

    def dump(tex_info: dict | None, stem: str) -> tuple[str | None, bytes | None, str | None]:
        """Returns (object_path_or_uri, raw_bytes, mime_type)."""
        if not tex_info or "index" not in tex_info:
            return None, None, None
        tex = meta["textures"][tex_info["index"]]
        image_index = tex.get("source")
        if image_index is None:
            return None, None, None
        blob, mime = _image_bytes(meta, bin_blob, int(image_index))
        ext = _ext_for_mime(mime)
        content_type = {
            "png": "image/png",
            "jpg": "image/jpeg",
            "webp": "image/webp",
        }.get(ext, "application/octet-stream")

        if storage is not None:
            # Upload to object storage with content-addressed path
            content_hash = _sha256_hex(blob)
            object_path = f"pbr-materials/{tenant_id}/{content_hash}.{ext}"
            storage.put_bytes(object_path, content_type, blob)
            return object_path, blob, content_type
        else:
            # Local development: use relative path for local storage compatibility
            # The path is relative to the cache directory, which should be configured
            # as the base for LocalDirStorage in development environments
            content_hash = _sha256_hex(blob)
            rel_path = f"local-pbr-cache/{stem}-{content_hash[:12]}.{ext}"
            path = out_dir / f"{stem}-{content_hash[:12]}.{ext}"
            path.write_bytes(blob)
            # Return relative path (not file:// URI) for RenderFileRefV1 compatibility
            return rel_path, blob, content_type

    base_path, base_blob, base_mime = dump(pbr.get("baseColorTexture"), "basecolor")
    if not base_path:
        raise ValueError(f"missing baseColorTexture in {glb_path}")
    mr_path, mr_blob, mr_mime = dump(pbr.get("metallicRoughnessTexture"), "metallic_roughness")
    normal_path, normal_blob, normal_mime = dump(mat.get("normalTexture"), "normal")
    ao_path, ao_blob, ao_mime = dump(mat.get("occlusionTexture"), "ao")

    # glTF 2.0 spec: metallicRoughnessTexture only uses G (roughness) and B (metallic).
    # R and A channels MUST be ignored. occlusionTexture is separate and only uses R.
    # If occlusionTexture is not defined, the material has NO ambient occlusion.
    # We do NOT infer AO from MR's R channel.

    # Extract PBR factors (glTF 2.0 spec: texture sample × factor)
    # baseColorFactor: [R, G, B, A] default [1, 1, 1, 1]
    # metallicFactor: default 1.0
    # roughnessFactor: default 1.0
    base_color_factor = pbr.get("baseColorFactor", [1.0, 1.0, 1.0, 1.0])
    metallic_factor = pbr.get("metallicFactor", 1.0)
    roughness_factor = pbr.get("roughnessFactor", 1.0)

    # normalTexture.scale: default 1.0
    normal_scale = 1.0
    normal_tex_info = mat.get("normalTexture")
    if normal_tex_info and isinstance(normal_tex_info, dict):
        normal_scale = normal_tex_info.get("scale", 1.0)

    # occlusionTexture.strength: default 1.0
    ao_strength = 1.0
    ao_tex_info = mat.get("occlusionTexture")
    if ao_tex_info and isinstance(ao_tex_info, dict):
        ao_strength = ao_tex_info.get("strength", 1.0)

    return {
        "base_color_uri": base_path,
        "normal_uri": normal_path,
        "roughness_uri": mr_path,
        "metallic_uri": mr_path,
        "ao_uri": ao_path,  # None if no occlusionTexture defined
        # PBR factors for glTF spec compliance
        "_base_color_factor": base_color_factor,
        "_metallic_factor": metallic_factor,
        "_roughness_factor": roughness_factor,
        "_normal_scale": normal_scale,
        "_ao_strength": ao_strength,
        # Store raw data for metadata building
        "_base_color_data": (base_blob, base_mime),
        "_normal_data": (normal_blob, normal_mime),
        "_metallic_roughness_data": (mr_blob, mr_mime),
        "_ao_data": (ao_blob, ao_mime),
    }


def _license_from_glb(glb_path: Path) -> tuple[str, str, str, str]:
    meta, _ = _parse_glb(glb_path)
    extras = (meta.get("asset") or {}).get("extras") or {}
    missing = [
        key
        for key in ("license", "source", "author")
        if not str(extras.get(key) or "").strip()
    ]
    if missing:
        raise ValueError(
            f"{glb_path.name}: missing required Sketchfab license metadata: {missing}"
        )
    license_raw = str(extras["license"]).strip()
    upper_license = license_raw.upper()
    if "CC-BY-4.0" in upper_license or "CC-BY 4.0" in upper_license:
        license_name = "CC-BY-4.0"
    else:
        raise ValueError(
            f"{glb_path.name}: unsupported or unverified license {license_raw!r}"
        )
    source = str(extras["source"]).strip()
    if not source.startswith(("https://", "http://")):
        raise ValueError(f"{glb_path.name}: license source must be an audit URL")
    title = str(extras.get("title") or glb_path.stem)
    author = str(extras["author"]).strip()
    return license_name, source, title, author


def _texture_set_hash(
    uris: list[str | None],
    *,
    raw_data: dict[str, tuple[bytes | None, str | None] | None] | None = None,
) -> str:
    """Compute texture set hash from URIs or raw bytes data.

    If raw_data is provided (from object storage upload), use the bytes directly.
    Otherwise, read from local file paths (development mode only).
    """
    parts: list[bytes] = []
    raw_data = raw_data or {}

    # Ordered list of (uri_index, data_key) pairs for raw data lookup
    # The uris list is: [base_color, normal, roughness, metallic, ao]
    uri_index_to_data_key = [
        "_base_color_data",       # index 0: base_color_uri
        "_normal_data",           # index 1: normal_uri
        "_metallic_roughness_data",  # index 2: roughness_uri
        "_metallic_roughness_data",  # index 3: metallic_uri (same packed texture)
        "_ao_data",               # index 4: ao_uri
    ]

    for i, uri in enumerate(uris):
        if not uri:
            continue

        # Try to get raw data first (object storage mode)
        if i < len(uri_index_to_data_key):
            data_key = uri_index_to_data_key[i]
            if data_key in raw_data:
                data_tuple = raw_data[data_key]
                if data_tuple and data_tuple[0] is not None:
                    parts.append(data_tuple[0])
                    continue

        # Fallback: read from local file (development mode)
        # Handle both file:// URIs and relative paths
        if uri.startswith("file://"):
            path = Path(uri.removeprefix("file://"))
            if path.exists():
                parts.append(path.read_bytes())
        elif not uri.startswith(("pbr-materials/", "local-pbr-cache/")):
            # Skip object storage paths in development mode
            # For relative local paths, try to read from cache directory
            pass

    if not parts:
        raise ValueError("no textures to hash")
    # 顺序无关：按内容 hash 排序后再汇总
    digests = sorted(_sha256_hex(p).encode() for p in parts)
    return _sha256_hex(b"".join(digests))


def _build_texture_files_metadata(
    maps: dict[str, str | None],
    *,
    license_id: str,
    quality_version: str,
) -> dict[str, dict]:
    """Build texture_files metadata for render_params_json.

    Each texture slot that has a URI gets an entry with object_path, sha256, byte_size,
    content_type, license_id, and quality_version. This is required by the production
    render compiler.

    Note: glTF metallic-roughness packed textures are stored with both roughness and
    metallic pointing to the same object_path. The driver detects this and uses
    G channel for roughness and B channel for metallic.
    """
    texture_files: dict[str, dict] = {}

    # Map slot names to their data keys
    # Note: roughness and metallic both use the same packed texture data
    slot_data_mapping = {
        "base_color": ("base_color_uri", "_base_color_data"),
        "normal": ("normal_uri", "_normal_data"),
        "roughness": ("roughness_uri", "_metallic_roughness_data"),
        "metallic": ("metallic_uri", "_metallic_roughness_data"),
        "ao": ("ao_uri", "_ao_data"),
    }

    for slot_name, (uri_key, data_key) in slot_data_mapping.items():
        uri = maps.get(uri_key)
        if not uri:
            continue

        # Get raw data if available (from object storage upload)
        data_tuple = maps.get(data_key)
        if data_tuple and data_tuple[0] is not None:
            content, content_type = data_tuple
            sha256 = _sha256_hex(content)
            byte_size = len(content)
        else:
            # Fallback: read from local file
            path = Path(uri.removeprefix("file://"))
            if not path.exists():
                continue
            content = path.read_bytes()
            suffix = path.suffix.lower()
            content_type = {
                ".png": "image/png",
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".webp": "image/webp",
            }.get(suffix, "application/octet-stream")
            sha256 = _sha256_hex(content)
            byte_size = len(content)

        # Determine object_path (relative path for object storage, or None for file://)
        object_path = None
        if not uri.startswith("file://"):
            object_path = uri

        texture_files[slot_name] = {
            "object_path": object_path,
            "sha256": sha256,
            "byte_size": byte_size,
            "content_type": content_type,
            "license_id": license_id,
            "quality_version": quality_version,
        }

    return texture_files


def promote_one(
    session,
    *,
    tenant_id: str,
    actor_id: str,
    downloads_dir: Path,
    cache_dir: Path,
    item: dict[str, object],
    storage=None,
) -> dict:
    code = str(item["code"])
    category = str(item["semantic_category"])
    glb_path = downloads_dir / str(item["glb"])
    if not glb_path.exists():
        raise FileNotFoundError(glb_path)

    out_dir = cache_dir / code
    maps = extract_material_maps(glb_path, out_dir, storage=storage, tenant_id=tenant_id)
    # 另存源 GLB 便于复现
    glb_copy = out_dir / glb_path.name
    if not glb_copy.exists():
        glb_copy.write_bytes(glb_path.read_bytes())

    license_name, license_url, source_title, author = _license_from_glb(glb_path)
    title = str(item.get("name") or source_title)
    # Use content version as quality version and license name as license ID
    content_version = "v1"
    quality_version = content_version
    license_id = license_name

    tex_hash = _texture_set_hash(
        [
            maps["base_color_uri"],
            maps["normal_uri"],
            maps["roughness_uri"],
            maps["metallic_uri"],
            maps["ao_uri"],
        ],
        raw_data=maps,
    )
    texture_files_meta = _build_texture_files_metadata(
        maps, license_id=license_id, quality_version=quality_version
    )

    # Build render_params_json with PBR factors for glTF spec compliance
    render_params = {
        "source_glb": glb_path.name,
        "author": author,
        "tile_assumption_mm": [
            float(item["physical_width_mm"]),
            float(item["physical_height_mm"]),
        ],
        "texture_files": texture_files_meta,
        # glTF PBR factors: texture sample × factor
        "base_color_factor": maps.get("_base_color_factor", [1.0, 1.0, 1.0, 1.0]),
        "metallic_factor": maps.get("_metallic_factor", 1.0),
        "roughness_factor": maps.get("_roughness_factor", 1.0),
        "normal_scale": maps.get("_normal_scale", 1.0),
        "ao_strength": maps.get("_ao_strength", 1.0),
    }
    render_params.update(dict(item.get("render_params_overrides") or {}))

    service = DesignAssetCatalogService(session)
    existing = session.scalar(
        select(PbrMaterialAsset).where(
            PbrMaterialAsset.tenant_id == tenant_id,
            PbrMaterialAsset.code == code,
        )
    )
    if existing is None:
        asset = service.create_pbr_material_asset(
            tenant_id=tenant_id,
            data=PbrMaterialAssetCreate(
                code=code,
                name=title[:128],
                semantic_category=category,
                content_version="v1",
                semantic_tags=[category, "sketchfab", "cc-by-4.0"],
                base_color_uri=maps["base_color_uri"],
                normal_uri=maps["normal_uri"],
                roughness_uri=maps["roughness_uri"],
                metallic_uri=maps["metallic_uri"],
                ao_uri=maps["ao_uri"],
                texture_set_hash=tex_hash,
                physical_width_mm=float(item["physical_width_mm"]),
                physical_height_mm=float(item["physical_height_mm"]),
                render_params_json=render_params,
                license_status=C.LICENSE_STATUS_VERIFIED,
                license_name=license_name,
                license_source_url=license_url,
                source_uri=license_url,
                source_registry="sketchfab_download",
                quality_status=C.QUALITY_STATUS_PASSED,
            ),
            actor_id=actor_id,
        )
    else:
        asset = existing
        asset.deleted_at = None
        asset.name = title[:128]
        asset.semantic_category = category
        asset.content_version = asset.content_version or "v1"
        asset.license_status = C.LICENSE_STATUS_VERIFIED
        asset.license_name = license_name
        asset.license_source_url = license_url
        asset.source_uri = license_url
        asset.source_registry = "sketchfab_download"
        asset.quality_status = C.QUALITY_STATUS_PASSED
        asset.base_color_uri = maps["base_color_uri"]
        asset.normal_uri = maps["normal_uri"]
        asset.roughness_uri = maps["roughness_uri"]
        asset.metallic_uri = maps["metallic_uri"]
        asset.ao_uri = maps["ao_uri"]
        asset.texture_set_hash = tex_hash
        asset.physical_width_mm = float(item["physical_width_mm"])
        asset.physical_height_mm = float(item["physical_height_mm"])
        asset.semantic_tags_json = [category, "sketchfab", "cc-by-4.0"]
        asset.render_params_json = render_params
        asset.updated_by = actor_id
        session.flush()

    issue = pbr_material_integrity_issue(asset)
    if issue is not None:
        raise RuntimeError(f"{code}: {issue.code} {issue.message}")

    service.activate_pbr_material_asset(
        tenant_id=tenant_id, asset_id=asset.id, actor_id=actor_id
    )
    return {
        "code": code,
        "category": category,
        "name": title,
        "author": author,
        "license_name": license_name,
        "license_source_url": license_url,
        "texture_set_hash": tex_hash,
        "maps": maps,
        "asset_id": asset.id,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", default=DEFAULT_TENANT_ID)
    parser.add_argument("--downloads-dir", type=Path, default=Path.home() / "Downloads")
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path("eval/renderer-fixtures/_asset-cache/pbr"),
    )
    parser.add_argument(
        "--notice-path",
        type=Path,
        default=Path("eval/renderer-fixtures/_asset-cache/pbr-notices.json"),
    )
    parser.add_argument("--actor-id", default="render-001-pbr-promote")
    parser.add_argument(
        "--extract-only",
        action="store_true",
        help="Only extract textures to cache, do not activate assets (for development)",
    )
    args = parser.parse_args()

    # Object storage is required for activation
    # Without --extract-only, we must have object storage configured
    storage = None
    if args.extract_only:
        print("Extract-only mode: textures will be cached but assets NOT activated")
    else:
        storage = build_storage(get_settings())
        print("Using object storage for texture uploads and asset activation")

    session = SessionLocal()
    notices: list[dict] = []
    try:
        for item in DEFAULT_PACK:
            code = str(item["code"])
            glb_path = args.downloads_dir / str(item["glb"])
            if not glb_path.exists():
                print(f"SKIP {code}: {glb_path} not found")
                continue

            if args.extract_only:
                # Extract-only mode: just cache textures, don't activate
                out_dir = args.cache_dir / code
                extract_material_maps(
                    glb_path, out_dir, storage=None, tenant_id=args.tenant_id
                )
                print(f"  extracted {code} to {out_dir}")
                notices.append({
                    "code": code,
                    "mode": "extract-only",
                    "cache_dir": str(out_dir),
                })
            else:
                # Full mode: extract, upload to object storage, and activate
                print(f"promote {code} from {item['glb']} ...")
                row = promote_one(
                    session,
                    tenant_id=args.tenant_id,
                    actor_id=args.actor_id,
                    downloads_dir=args.downloads_dir,
                    cache_dir=args.cache_dir,
                    item=item,
                    storage=storage,
                )
                notices.append(row)
                print(
                    f"  activated cat={row['category']} license={row['license_name']} "
                    f"hash={row['texture_set_hash'][:12]}…"
                )

        if not args.extract_only:
            session.commit()
        args.notice_path.parent.mkdir(parents=True, exist_ok=True)
        args.notice_path.write_text(
            json.dumps(
                {
                    "pack": "sketchfab pbr floor/wall/ceiling",
                    "attribution_required": True,
                    "mode": "extract-only" if args.extract_only else "full",
                    "assets": notices,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        mode_str = "extracted" if args.extract_only else "activated"
        print(f"done: {len(notices)} pbr assets {mode_str}; notice={args.notice_path}")
        return 0
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
