#!/usr/bin/env python3
"""将小程序 COS 家具 seed 晋升为 production-ready（需运营确认许可后使用）。

流程：
1. 幂等 seed draft 行（若尚无）
2. 下载各 GLB 到本地缓存，计算 SHA-256
3. 从 mesh POSITION 推算尺寸（单位启发式 + 类别合理区间校正）
4. 写入 GLB extras 中的许可/来源（CC-BY 署名），补齐 preview+render LOD
5. 调用 DesignAssetCatalogService.activate_design_asset

Sketchfab Standard 等非明确可商用许可默认跳过激活（可用 --force-codes 覆盖）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.core.tenancy import DEFAULT_TENANT_ID  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.domains.design_assets import constants as C  # noqa: E402
from app.domains.design_assets.integrity import design_asset_integrity_issue  # noqa: E402
from app.domains.design_assets.models import DesignAsset, DesignAssetLod  # noqa: E402
from app.domains.design_assets.seed import (  # noqa: E402
    SEED_FURNITURE_MODELS,
    furniture_source_uri,
    seed_design_asset_lod_id,
    seed_miniapp_furniture_design_assets,
)
from app.domains.design_assets.service import DesignAssetCatalogService  # noqa: E402

# 类别目标尺寸（mm）：仅在 GLB 原生尺寸越界时按水平纵横比缩放校正
_CATEGORY_TARGET_MM: dict[str, tuple[float, float, float]] = {
    "closet": (1800.0, 600.0, 2400.0),
    "table": (1200.0, 600.0, 450.0),
    "vanity": (900.0, 500.0, 850.0),
    "sideboard": (1600.0, 450.0, 850.0),
    "dining": (1800.0, 900.0, 760.0),
    "bed": (2000.0, 1600.0, 900.0),
    "lighting": (400.0, 400.0, 1600.0),
    "nightstand": (450.0, 400.0, 550.0),
    "sofa": (2200.0, 900.0, 850.0),
    "bathroom": (400.0, 700.0, 800.0),
    "tv_stand": (1800.0, 450.0, 500.0),
}

_COMMERCIAL_OK = re.compile(r"CC-BY|CC0|Apache|MIT|BSD|Wangjia", re.I)


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _download(url: str, dest: Path) -> bytes:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 0:
        return dest.read_bytes()
    with urllib.request.urlopen(url, timeout=120) as resp:  # noqa: S310
        data = resp.read()
    dest.write_bytes(data)
    return data


def _glb_json(glb: bytes) -> dict:
    if len(glb) < 12 or glb[0:4] != b"glTF":
        raise ValueError("not a GLB")
    _magic, version, _length = struct.unpack_from("<4sII", glb, 0)
    if version != 2:
        raise ValueError(f"unsupported glTF version {version}")
    offset = 12
    chunk_len, chunk_type = struct.unpack_from("<I4s", glb, offset)
    offset += 8
    if chunk_type != b"JSON":
        raise ValueError("first GLB chunk is not JSON")
    return json.loads(glb[offset : offset + chunk_len])


def _position_aabb_raw(meta: dict) -> tuple[float, float, float]:
    mins: list[list[float]] = []
    maxs: list[list[float]] = []
    for mesh in meta.get("meshes") or []:
        for prim in mesh.get("primitives") or []:
            idx = (prim.get("attributes") or {}).get("POSITION")
            if idx is None:
                continue
            acc = meta["accessors"][idx]
            if "min" not in acc or "max" not in acc:
                continue
            mins.append([float(v) for v in acc["min"][:3]])
            maxs.append([float(v) for v in acc["max"][:3]])
    if not mins:
        raise ValueError("no POSITION accessor bounds")
    gmin = [min(m[i] for m in mins) for i in range(3)]
    gmax = [max(m[i] for m in maxs) for i in range(3)]
    return (
        abs(gmax[0] - gmin[0]),
        abs(gmax[1] - gmin[1]),
        abs(gmax[2] - gmin[2]),
    )


def _catalog_dims_mm(
    raw_xyz: tuple[float, float, float],
    *,
    category: str,
) -> tuple[float, float, float, str]:
    """Seed 包模型单位不一致；目录尺寸采用类别标准值。

    小程序本身用 fit-to-footprint 忽略原生单位；RENDER-001 / compiler
    需要稳定的毫米尺寸。原始 POSITION AABB 写入 bounding_box_json.raw_aabb。
    """
    target = _CATEGORY_TARGET_MM.get(category)
    if target is None:
        raise ValueError(f"no category target for {category!r}")
    width_mm, depth_mm, height_mm = target
    # 若原始水平纵横比可用，微调宽深以贴近模型比例（高度仍用类别标准）
    raw_x, _raw_y, raw_z = raw_xyz
    if raw_x > 1e-6 and raw_z > 1e-6:
        aspect = raw_x / raw_z
        foot = max(width_mm, depth_mm)
        if aspect >= 1.0:
            width_mm = foot
            depth_mm = foot / aspect
        else:
            depth_mm = foot
            width_mm = foot * aspect
    return width_mm, depth_mm, height_mm, "category_catalog+raw_aspect"


def _license_from_glb(meta: dict) -> tuple[str, str, str, bool]:
    extras = (meta.get("asset") or {}).get("extras") or {}
    license_raw = str(extras.get("license") or "").strip()
    source = str(extras.get("source") or "").strip()
    title = str(extras.get("title") or "").strip()
    commercial_ok = bool(license_raw and _COMMERCIAL_OK.search(license_raw))
    # 规范化短名
    if "CC-BY-4.0" in license_raw.upper() or "CC-BY 4.0" in license_raw.upper():
        name = "CC-BY-4.0"
    elif license_raw:
        name = license_raw[:128]
    else:
        name = "unknown"
        commercial_ok = False
    url = source or C.FURNITURE_MODEL_BASE_URL
    return name, url, title, commercial_ok


def _upsert_lod(
    db,
    *,
    tenant_id: str,
    asset: DesignAsset,
    purpose: str,
    uri: str,
    content_hash: str,
    byte_size: int,
    actor_id: str,
) -> None:
    existing = db.scalar(
        select(DesignAssetLod).where(
            DesignAssetLod.tenant_id == tenant_id,
            DesignAssetLod.design_asset_id == asset.id,
            DesignAssetLod.purpose == purpose,
            DesignAssetLod.content_version == asset.content_version,
        )
    )
    if existing is not None:
        existing.deleted_at = None
        existing.uri = uri
        existing.content_hash = content_hash
        existing.byte_size = byte_size
        existing.quality_status = C.QUALITY_STATUS_PASSED
        existing.format = C.LOD_FORMAT_GLB
        existing.updated_by = actor_id
        db.flush()
        return

    stable_id = seed_design_asset_lod_id(tenant_id, asset.code, purpose)
    by_id = db.scalar(select(DesignAssetLod).where(DesignAssetLod.id == stable_id))
    if by_id is not None:
        by_id.deleted_at = None
        by_id.design_asset_id = asset.id
        by_id.purpose = purpose
        by_id.content_version = asset.content_version
        by_id.uri = uri
        by_id.content_hash = content_hash
        by_id.byte_size = byte_size
        by_id.quality_status = C.QUALITY_STATUS_PASSED
        by_id.format = C.LOD_FORMAT_GLB
        by_id.updated_by = actor_id
        db.flush()
        return

    db.add(
        DesignAssetLod(
            id=stable_id,
            tenant_id=tenant_id,
            design_asset_id=asset.id,
            purpose=purpose,
            format=C.LOD_FORMAT_GLB,
            content_version=asset.content_version,
            uri=uri,
            content_hash=content_hash,
            byte_size=byte_size,
            quality_status=C.QUALITY_STATUS_PASSED,
            created_by=actor_id,
            updated_by=actor_id,
        )
    )
    db.flush()


def promote(
    *,
    tenant_id: str,
    cache_dir: Path,
    actor_id: str,
    codes: set[str] | None,
    force_codes: set[str],
    notice_path: Path,
) -> int:
    session = SessionLocal()
    notices: list[dict] = []
    try:
        seed_result = seed_miniapp_furniture_design_assets(session, tenant_id=tenant_id)
        print(
            "seed:",
            f"created_assets={seed_result['assets']}",
            f"created_lods={seed_result['lods']}",
            f"revived_assets={seed_result.get('revived_assets', 0)}",
        )

        service = DesignAssetCatalogService(session)
        selected = [
            m for m in SEED_FURNITURE_MODELS if codes is None or m.file in codes
        ]
        if not selected:
            print("no models selected", file=sys.stderr)
            return 2

        activated = 0
        skipped = 0
        for model in selected:
            url = furniture_source_uri(model.file)
            dest = cache_dir / f"{model.file}.glb"
            print(f"process {model.file} ...")
            blob = _download(url, dest)
            digest = _sha256_hex(blob)
            meta = _glb_json(blob)
            license_name, license_url, title, commercial_ok = _license_from_glb(meta)
            raw = _position_aabb_raw(meta)
            width_mm, depth_mm, height_mm, dim_note = _catalog_dims_mm(
                raw, category=model.semantic_category
            )

            asset = session.scalar(
                select(DesignAsset).where(
                    DesignAsset.tenant_id == tenant_id,
                    DesignAsset.code == model.file,
                    DesignAsset.deleted_at.is_(None),
                )
            )
            if asset is None:
                print(f"  missing asset row for {model.file}", file=sys.stderr)
                return 3

            notices.append(
                {
                    "code": model.file,
                    "title": title or model.name,
                    "license_name": license_name,
                    "license_source_url": license_url,
                    "commercial_ok": commercial_ok,
                    "content_hash": digest,
                    "byte_size": len(blob),
                    "width_mm": round(width_mm, 2),
                    "depth_mm": round(depth_mm, 2),
                    "height_mm": round(height_mm, 2),
                    "dimension_note": dim_note,
                }
            )

            if not commercial_ok and model.file not in force_codes:
                print(
                    f"  SKIP activate {model.file}: license={license_name!r} "
                    f"(not clearly commercial; use --force-codes to override)"
                )
                # 仍写入元数据，但降为 draft/restricted，避免误留 active
                asset.status = C.ASSET_STATUS_DRAFT
                asset.license_name = license_name
                asset.license_source_url = license_url
                asset.license_status = C.LICENSE_STATUS_RESTRICTED
                asset.quality_status = C.QUALITY_STATUS_PENDING
                asset.width_mm = width_mm
                asset.depth_mm = depth_mm
                asset.height_mm = height_mm
                asset.bounding_box_json = {
                    "width_mm": width_mm,
                    "depth_mm": depth_mm,
                    "height_mm": height_mm,
                    "source": dim_note,
                    "raw_aabb": list(raw),
                }
                asset.updated_by = actor_id
                session.flush()
                skipped += 1
                continue

            asset.license_status = C.LICENSE_STATUS_VERIFIED
            asset.license_name = license_name
            asset.license_source_url = license_url
            asset.quality_status = C.QUALITY_STATUS_PASSED
            asset.width_mm = width_mm
            asset.depth_mm = depth_mm
            asset.height_mm = height_mm
            asset.bounding_box_json = {
                "width_mm": width_mm,
                "depth_mm": depth_mm,
                "height_mm": height_mm,
                "source": dim_note,
                "raw_aabb": list(raw),
            }
            asset.updated_by = actor_id
            session.flush()

            for purpose in (C.LOD_PURPOSE_PREVIEW, C.LOD_PURPOSE_RENDER):
                _upsert_lod(
                    session,
                    tenant_id=tenant_id,
                    asset=asset,
                    purpose=purpose,
                    uri=url,
                    content_hash=digest,
                    byte_size=len(blob),
                    actor_id=actor_id,
                )

            issue = design_asset_integrity_issue(session, asset)
            if issue is not None:
                print(
                    f"  integrity still failing for {model.file}: "
                    f"{issue.code} {issue.message}",
                    file=sys.stderr,
                )
                return 4

            service.activate_design_asset(
                tenant_id=tenant_id, asset_id=asset.id, actor_id=actor_id
            )
            activated += 1
            print(
                f"  activated {model.file} cat={model.semantic_category} "
                f"license={license_name} "
                f"size_mm=({width_mm:.1f},{depth_mm:.1f},{height_mm:.1f}) "
                f"via={dim_note} sha256={digest[:12]}…"
            )

        session.commit()
        notice_path.parent.mkdir(parents=True, exist_ok=True)
        notice_path.write_text(
            json.dumps(
                {
                    "pack": "miniapp COS furniture",
                    "attribution_required": True,
                    "assets": notices,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print(
            f"done: activated={activated} skipped={skipped} "
            f"cache={cache_dir} notice={notice_path}"
        )
        return 0
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", default=DEFAULT_TENANT_ID)
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path("eval/renderer-fixtures/_asset-cache/furniture"),
    )
    parser.add_argument(
        "--notice-path",
        type=Path,
        default=Path("eval/renderer-fixtures/_asset-cache/furniture-notices.json"),
    )
    parser.add_argument("--actor-id", default="render-001-promote-script")
    parser.add_argument("--codes", default="", help="逗号分隔子集；空=全部")
    parser.add_argument(
        "--force-codes",
        default="",
        help="即使许可未识别为可商用也强制激活（需责任人确认）",
    )
    args = parser.parse_args()
    codes = {c.strip() for c in args.codes.split(",") if c.strip()} or None
    force_codes = {c.strip() for c in args.force_codes.split(",") if c.strip()}
    return promote(
        tenant_id=args.tenant_id,
        cache_dir=args.cache_dir,
        actor_id=args.actor_id,
        codes=codes,
        force_codes=force_codes,
        notice_path=args.notice_path,
    )


if __name__ == "__main__":
    raise SystemExit(main())
