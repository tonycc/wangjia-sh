"""已上架设计资产按新版派生器（fbx-obj-derivation-v6，修正三角朝向）原地重新派生。

不建新版本：把每个资产生效版本的派生任务重置为排队，派生 Worker 用同一份源模型重跑，完成后
资产自动使用新产物。只作用于本机配置（.env）指向的数据库和对象存储。

先重建并重启模型派生 Worker，再执行（在 apps/api 下）：
  uv run python scripts/rederive_design_assets.py plan                       # 列出状态
  uv run python scripts/rederive_design_assets.py start --asset DA-1D5B9E21   # 或 --all
  uv run python scripts/rederive_design_assets.py plan                       # 看进度
  uv run python scripts/rederive_design_assets.py preview --asset DA-1D5B9E21 # 下载正面外观图
状态：needed 待重新派生 / deriving 派生中 / up_to_date 已是新版 / failed 派生失败（start 会重排）/
no_job 没有可重跑的派生任务。外观图对比图写入 runs/rederive/（已被 git 忽略）。
"""

from __future__ import annotations

import argparse
import io
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.core.storage import Storage, build_design_model_storage  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.domains.design_assets.active_artifacts import (  # noqa: E402
    APPEARANCE_REF_DEFAULT_VARIANT,
    PURPOSE_APPEARANCE_REF,
    resolve_asset_binding_snapshot,
)
from app.domains.design_assets.rederive import (  # noqa: E402
    RederiveError,
    RederiveItem,
    list_rederive_items,
    requeue_rederive,
)
from app.domains.identity.seed import DEFAULT_TENANT_ID  # noqa: E402

OUTPUT_DIR = Path(__file__).resolve().parents[1] / "runs" / "rederive"
_APPEARANCE_KEY = (PURPOSE_APPEARANCE_REF, APPEARANCE_REF_DEFAULT_VARIANT)


def _print_items(items: list[RederiveItem]) -> None:
    for item in items:
        job = item.job
        job_text = "-" if job is None else " ".join(filter(None, (job.status, job.error_code)))
        print(
            f"{item.state:11} {item.asset.semantic_category:16} {item.asset.code:14} "
            f"派生器 v{item.generation or '?'}  任务 {job_text}"
        )
    totals = Counter(item.state for item in items)
    print("合计：" + "，".join(f"{k} {v}" for k, v in sorted(totals.items())))


def _read(storage: Storage, path: str) -> bytes:
    body = storage.open_object(path).body
    try:
        return body.read()
    finally:
        close = getattr(body, "close", None)
        if callable(close):
            close()


def _preview(db, storage: Storage, items: list[RederiveItem]) -> None:
    from PIL import Image, ImageDraw

    tile, rows = 320, []
    for item in items:
        artifact = resolve_asset_binding_snapshot(db, item.asset).artifacts.get(_APPEARANCE_KEY)
        if artifact is None:
            job = item.job
            detail = "-" if job is None else " ".join(
                filter(None, (job.status, job.current_stage, job.error_code, job.error_message))
            )
            print(f"{item.asset.code}: 没有正面外观图（状态 {item.state}，任务 {detail}）")
        else:
            data = _read(storage, artifact.object_path)
            name = f"{item.asset.code}-v{item.generation or 'x'}-front.webp"
            (OUTPUT_DIR / name).write_bytes(data)
            rows.append((item, Image.open(io.BytesIO(data)).convert("RGB").resize((tile, tile))))
    if not rows:
        print("所选资产没有可用的正面外观图")
        return
    columns = 4
    sheet = Image.new(
        "RGB", (tile * columns, (tile + 24) * ((len(rows) + columns - 1) // columns)), "white"
    )
    draw = ImageDraw.Draw(sheet)
    for index, (item, image) in enumerate(rows):
        left, top = (index % columns) * tile, (index // columns) * (tile + 24)
        sheet.paste(image, (left, top + 24))
        draw.text((left + 6, top + 5), f"{item.asset.code} v{item.generation or '?'}", fill="black")
    out = OUTPUT_DIR / f"preview-{datetime.now():%H%M%S}.png"
    sheet.save(out)
    print(f"{len(rows)} 张正面外观图：{out}")


def _enqueue(job_ids: list[str]) -> None:
    if not job_ids:
        return
    try:
        from app.workers.design_asset_tasks import CeleryDesignAssetDerivationQueue

        queue = CeleryDesignAssetDerivationQueue()
        for job_id in job_ids:
            queue.enqueue_design_asset_derivation(job_id)
        print(f"已投递 {len(job_ids)} 个派生任务")
    except Exception as error:  # noqa: BLE001 - 定时派发会补投 queued 任务
        print(f"投递队列失败（{error.__class__.__name__}），等待定时派发补投")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("mode", choices=["plan", "start", "preview"])
    parser.add_argument("--asset", action="append", help="资产 code 或 id，可重复")
    parser.add_argument("--all", action="store_true", help="start：处理全部待重新派生的资产")
    parser.add_argument("--force", action="store_true", help="start：已是新版的也重跑")
    parser.add_argument("--limit", type=int, help="start：最多重排几个")
    parser.add_argument("--tenant", default=DEFAULT_TENANT_ID)
    args = parser.parse_args()
    if args.mode == "start" and not (args.asset or args.all):
        parser.error("start 需要 --asset 或 --all")

    settings = get_settings()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with SessionLocal() as db:
        items = list_rederive_items(db, tenant_id=args.tenant, selectors=args.asset)
        if args.asset and not items:
            sys.exit("没有匹配的已上架资产")
        if args.mode == "plan":
            _print_items(items)
        elif args.mode == "preview":
            _preview(db, build_design_model_storage(settings), items)
        else:
            states = {"needed", "failed"} | ({"up_to_date"} if args.force else set())
            todo = [item for item in items if item.state in states][: args.limit]
            job_ids = []
            for item in todo:
                try:
                    requeue_rederive(db, item)
                    job_ids.append(item.job.id)
                    print(f"已重排 {item.asset.code}")
                except RederiveError as error:
                    db.rollback()
                    print(f"跳过：{error}")
            _enqueue(job_ids)
            rest = Counter(item.state for item in items if item not in todo)
            if rest:
                print("未处理：" + "，".join(f"{k} {v}" for k, v in sorted(rest.items())))


if __name__ == "__main__":
    main()
