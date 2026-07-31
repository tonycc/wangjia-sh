"""清空开发环境渲染历史，供相机契约干净切换前使用。

默认只预览数量；必须显式传入 ``--confirm-delete-render-history`` 才会写库。
脚本拒绝 production，且不会删除用户、户型快照、家具布局或风格模板。
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable
from pathlib import Path

from sqlalchemy import delete, func, select, update

# 允许 `python scripts/clear_render_history.py` 从 apps/api 运行。
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.core.storage import build_storage  # noqa: E402
from app.core.storage_s3 import S3Storage  # noqa: E402
from app.db import models as db_models  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.domains.outbox.models import OutboxEvent  # noqa: E402
from app.domains.scene_compiler.models import CompiledSceneArtifact  # noqa: E402

RENDER_MODELS = (
    db_models.RenderRecoveryDecisionReport,
    db_models.RenderRecoveryDecision,
    db_models.RenderQualityReport,
    db_models.RenderAttempt,
    db_models.RenderAsset,
    db_models.RenderScene,
    CompiledSceneArtifact,
    db_models.SceneSpecSnapshot,
    db_models.DailyQuotaLedger,
    db_models.RenderJob,
)


def _count_rows(session) -> dict[str, int]:
    return {
        model.__tablename__: int(
            session.scalar(select(func.count()).select_from(model)) or 0
        )
        for model in RENDER_MODELS
    }


def _delete_object_prefixes(job_ids: Iterable[str]) -> int:
    storage = build_storage(get_settings())
    if not isinstance(storage, S3Storage):
        raise RuntimeError("对象清理仅支持当前 S3Storage 后端")
    deleted = 0
    for job_id in job_ids:
        prefix = f"render-jobs/{job_id}/"
        paginator = storage.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=storage.bucket, Prefix=prefix):
            keys = [
                {"Key": item["Key"]}
                for item in page.get("Contents", [])
                if isinstance(item, dict) and item.get("Key")
            ]
            if not keys:
                continue
            storage.client.delete_objects(
                Bucket=storage.bucket,
                Delete={"Objects": keys, "Quiet": True},
            )
            deleted += len(keys)
    return deleted


def main() -> int:
    parser = argparse.ArgumentParser(description="清空开发环境渲染历史")
    parser.add_argument(
        "--confirm-delete-render-history",
        action="store_true",
        help="确认删除数据库中的全部渲染任务、场景、资产、报告、尝试和对应额度流水",
    )
    parser.add_argument(
        "--delete-objects",
        action="store_true",
        help="同时删除对象存储中 render-jobs/<job-id>/ 前缀下的文件",
    )
    args = parser.parse_args()
    settings = get_settings()
    if settings.environment == "production":
        raise SystemExit("拒绝执行：该脚本只能用于非 production 环境")

    with SessionLocal() as session:
        counts = _count_rows(session)
        job_ids = list(session.scalars(select(db_models.RenderJob.id)))
        print("待清理渲染数据：")
        for table, count in counts.items():
            print(f"  {table}: {count}")
        print(f"  render object prefixes: {len(job_ids)}")
        if not args.confirm_delete_render_history:
            print("当前为预览；未执行删除。")
            return 0

        # 线索属于业务数据，只解除对旧渲染任务的可空引用。
        session.execute(
            update(db_models.ConsultLead)
            .where(db_models.ConsultLead.render_job_id.is_not(None))
            .values(render_job_id=None)
        )
        session.execute(
            delete(OutboxEvent).where(OutboxEvent.event_type.like("render.%"))
        )
        for model in RENDER_MODELS:
            session.execute(delete(model))
        session.commit()

    deleted_objects = 0
    if args.delete_objects and job_ids:
        deleted_objects = _delete_object_prefixes(job_ids)
    print(
        "清理完成："
        f"数据库渲染表 {sum(counts.values())} 行，"
        f"对象存储 {deleted_objects} 个对象。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
