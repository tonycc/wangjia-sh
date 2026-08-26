"""清空开发环境设计资产目录，供本地重导/UAT 前使用。

默认只预览数量；必须显式传入 ``--confirm-delete-design-assets`` 才会写库。
脚本拒绝 production。不删除语义品类目录（design_asset_semantic_categories）、
用户、户型快照、风格模板或渲染历史。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import delete, func, select, text, update

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.core.storage import build_design_model_storage  # noqa: E402
from app.core.storage_s3 import S3Storage  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.domains.design_assets.models import (  # noqa: E402
    DesignAsset,
    DesignAssetArtifact,
    DesignAssetDerivationJob,
    DesignAssetReview,
    DesignAssetSemanticCategory,
    DesignAssetSourceUploadIntent,
    DesignAssetStyleBinding,
    DesignAssetValidationReport,
    DesignAssetVersion,
)

DESIGN_ASSET_MODELS_DELETE_ORDER = (
    DesignAssetValidationReport,
    DesignAssetArtifact,
    DesignAssetDerivationJob,
    DesignAssetSourceUploadIntent,
    DesignAssetReview,
    DesignAssetStyleBinding,
    DesignAssetVersion,
    DesignAsset,
)

COUNT_MODELS = DESIGN_ASSET_MODELS_DELETE_ORDER + (DesignAssetSemanticCategory,)


def _count_rows(session) -> dict[str, int]:
    return {
        model.__tablename__: int(session.scalar(select(func.count()).select_from(model)) or 0)
        for model in COUNT_MODELS
    }


def _delete_object_prefix(storage: S3Storage, prefix: str) -> int:
    deleted = 0
    errors: list[str] = []
    paginator = storage.client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=storage.bucket, Prefix=prefix):
        keys = [
            {"Key": item["Key"]}
            for item in page.get("Contents", [])
            if isinstance(item, dict) and item.get("Key")
        ]
        if not keys:
            continue
        response = storage.client.delete_objects(
            Bucket=storage.bucket,
            Delete={"Objects": keys, "Quiet": False},
        )
        deleted += len(response.get("Deleted") or [])
        for err in response.get("Errors") or []:
            key = err.get("Key", "?")
            code = err.get("Code", "?")
            message = err.get("Message", "")
            errors.append(f"{key}: {code} {message}".strip())
    if errors:
        raise RuntimeError(
            "S3 delete_objects 部分失败: " + "; ".join(errors[:20])
            + (f" …共 {len(errors)} 项" if len(errors) > 20 else "")
        )
    return deleted


def main() -> int:
    parser = argparse.ArgumentParser(description="清空开发环境设计资产")
    parser.add_argument(
        "--confirm-delete-design-assets",
        action="store_true",
        help="确认删除设计资产主数据、版本、派生任务、产物与校验报告",
    )
    parser.add_argument(
        "--delete-objects",
        action="store_true",
        help="同时删除对象存储 design-assets/ 前缀下的文件",
    )
    args = parser.parse_args()
    settings = get_settings()
    if settings.environment == "production":
        raise SystemExit("拒绝执行：该脚本只能用于非 production 环境")

    with SessionLocal() as session:
        counts = _count_rows(session)
        print("设计资产相关数据：")
        for table, count in counts.items():
            note = "（保留）" if table == DesignAssetSemanticCategory.__tablename__ else ""
            print(f"  {table}: {count}{note}")
        if not args.confirm_delete_design_assets:
            print("当前为预览；未执行删除。")
            return 0

        session.execute(update(DesignAsset).values(active_version_id=None))
        session.execute(
            update(DesignAssetArtifact).values(derived_from_artifact_id=None)
        )
        # 遗留表：模型已移除，部分本地库 migration 尚未 drop。
        session.execute(text("DELETE FROM design_asset_lods"))
        for model in DESIGN_ASSET_MODELS_DELETE_ORDER:
            session.execute(delete(model))
        session.commit()

    deleted_objects = 0
    object_error: str | None = None
    if args.delete_objects:
        storage = build_design_model_storage(settings)
        if not isinstance(storage, S3Storage):
            object_error = "对象清理仅支持当前 S3Storage 后端"
        else:
            try:
                deleted_objects = _delete_object_prefix(storage, "design-assets/")
                print(f"  对象存储 bucket={storage.bucket} prefix=design-assets/")
            except Exception as exc:  # noqa: BLE001
                object_error = str(exc)
                print(f"  对象存储清理失败（数据库已清空）: {exc}")

    deleted_rows = sum(
        counts[model.__tablename__]
        for model in DESIGN_ASSET_MODELS_DELETE_ORDER
    )
    print(
        "清理完成："
        f"数据库设计资产表 {deleted_rows} 行，"
        f"对象存储 {deleted_objects} 个对象。"
    )
    if object_error:
        print("提示：对象存储未清理，请检查 design_model_storage 凭证或改指向本地 MinIO。")
    return 1 if object_error and args.delete_objects else 0


if __name__ == "__main__":
    raise SystemExit(main())
