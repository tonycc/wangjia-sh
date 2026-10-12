"""RENDER-DOC-000：用户方案文档 → 单房间效果图的本机真实出图验证。

只供开发机使用：直接读本机数据库建单、冻结、同步执行 worker 渲染链，不经 HTTP、
不扣配额；结果写入 apps/api/runs/render-doc/（已被 git 忽略）。

用法（在 apps/api 下）：
  uv run python scripts/render_doc_spike.py rooms --document runs/render-doc/plan-AHQJ17.json
  uv run python scripts/render_doc_spike.py freeze --document ... --room room-142
  uv run python scripts/render_doc_spike.py render --document ... --room room-142 [--style CODE]
  uv run python scripts/render_doc_spike.py fetch --job <job_id>   # 下载已有任务的图
  也可用 --plan-id 读取服务端 plan_documents 中该户型最近一次保存的文档。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from time import perf_counter
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.storage import build_storage  # noqa: E402
from app.db import models as db_models  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.domains.ai_models.service import AiModelService  # noqa: E402
from app.domains.identity.seed import DEFAULT_TENANT_ID  # noqa: E402
from app.domains.plan_documents.schemas import PlanDocument  # noqa: E402
from app.domains.rendering.config_freeze import build_renderer_config_snapshot  # noqa: E402
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus  # noqa: E402
from app.domains.rendering.semantic_map import render_room_semantic  # noqa: E402
from app.domains.scenes.document_freezing import (  # noqa: E402
    auto_camera_params,
    freeze_document_scene,
    resolve_document_room,
)
from app.domains.scenes.document_layout import (  # noqa: E402
    UNRENDERABLE_ROOM_TYPES,
    room_type_label,
)
from app.domains.scenes.service import SceneSpecSnapshotService  # noqa: E402

OUTPUT_DIR = Path(__file__).resolve().parents[1] / "runs" / "render-doc"


def _load_document(db: Session, args: argparse.Namespace) -> PlanDocument:
    if args.document:
        return PlanDocument.model_validate_json(Path(args.document).read_text("utf-8"))
    query = select(db_models.PlanDocumentRecord).where(
        db_models.PlanDocumentRecord.source_plan_id == args.plan_id,
        db_models.PlanDocumentRecord.deleted_at.is_(None),
    )
    record = db.scalars(query.order_by(db_models.PlanDocumentRecord.updated_at.desc())).first()
    if record is None or record.document is None:
        sys.exit(f"服务端没有户型 {args.plan_id} 的方案文档，请改用 --document")
    return PlanDocument.model_validate(record.document)


def _structure(db: Session, document: PlanDocument) -> db_models.StructureSnapshot:
    snapshot_id = str(document.source.structureSnapshotId)
    row = db.get(db_models.StructureSnapshot, snapshot_id)
    if row is None:
        sys.exit(f"本机数据库没有结构快照 {snapshot_id}；请先在小程序里重新导入该户型")
    return row


def _style(db: Session, code: str | None) -> db_models.StyleTemplate:
    query = select(db_models.StyleTemplate).where(db_models.StyleTemplate.enabled.is_(True))
    if code:
        query = query.where(
            (db_models.StyleTemplate.code == code) | (db_models.StyleTemplate.id == code)
        )
    style = db.scalars(query.order_by(db_models.StyleTemplate.code)).first()
    if style is None:
        sys.exit(f"没有可用风格 {code or ''}")
    return style


def _user(db: Session, user_id: str | None) -> db_models.User:
    if user_id:
        user = db.get(db_models.User, user_id)
    else:
        user = db.scalars(select(db_models.User).order_by(db_models.User.created_at)).first()
    if user is None:
        sys.exit("本机数据库没有用户，请先用小程序登录一次")
    return user


def _rooms(db: Session, args: argparse.Namespace) -> None:
    document = _load_document(db, args)
    structure = _structure(db, document)
    for room_id, room in sorted(document.rooms.items()):
        if room.type in UNRENDERABLE_ROOM_TYPES:
            print(f"{room_id:16} {room.name:8} 跳过（{room.type}）")
            continue
        try:
            context = resolve_document_room(structure, document, room_id)
        except Exception as exc:  # noqa: BLE001 — 列表模式逐房报告
            print(f"{room_id:16} {room.name:8} 无法对应结构房间：{exc}")
            continue
        names = "、".join(item.name for item in context.layout.items) or "无家具"
        print(f"{room_id:16} {room.name:8} → {context.room.id:12} {names}")


def _create_job(
    db: Session,
    args: argparse.Namespace,
    document: PlanDocument,
) -> tuple[db_models.RenderJob, db_models.RenderScene, db_models.StyleTemplate, object]:
    tenant_id = args.tenant
    AiModelService(db).get_default_entity(tenant_id=tenant_id)
    structure = _structure(db, document)
    style = _style(db, args.style)
    user = _user(db, args.user_id)
    context = resolve_document_room(structure, document, args.room)
    camera = json.loads(args.camera) if args.camera else auto_camera_params(context)
    if args.camera:
        camera = {"v": 3, "selection_mode": "user", **camera}
    job = db_models.RenderJob(
        id=str(uuid4()),
        tenant_id=tenant_id,
        user_id=user.id,
        floor_plan_snapshot_id=structure.floor_plan_snapshot_id,
        structure_snapshot_id=structure.id,
        style_template_id=style.id,
        status=RenderJobStatus.QUEUED.value,
        renderer_config_snapshot_json=build_renderer_config_snapshot(db, tenant_id),
    )
    db.add(job)
    db.flush()
    scene = db_models.RenderScene(
        id=str(uuid4()),
        render_job_id=job.id,
        room_type=room_type_label(document, args.room),
        structure_room_id=context.room.id,
        camera_params=camera,
        status=RenderSceneStatus.PENDING.value,
    )
    db.add(scene)
    db.flush()
    freeze_document_scene(
        db, job=job, structure_snapshot=structure, style_template=style,
        scene=scene, context=context,
    )
    return job, scene, style, context


def _print_frozen(db: Session, job, scene, style, context, settings) -> dict:
    spec = SceneSpecSnapshotService(db).load_spec(
        tenant_id=job.tenant_id, snapshot_id=scene.scene_spec_snapshot_id
    )
    print(f"风格：{style.name}（{style.code}）  场景房型：{scene.room_type}")
    print(f"结构房间：{context.room.id}")
    print(f"机位：{json.dumps(scene.camera_params, ensure_ascii=False)}")
    for item in spec.design.furniture_instances:
        asset = item.asset_id or "无资产（地面足迹）"
        print(
            f"  {item.name:6} {item.slot_id:28} "
            f"中心=({item.world_x_mm:.0f},{item.world_z_mm:.0f}) "
            f"{item.width_mm:.0f}×{item.depth_mm:.0f}×{item.height_mm:.0f} "
            f"朝向={item.orientation_deg:.0f}° 资产={asset}"
        )
    if context.layout.skipped:
        print(f"  未进入控制图：{context.layout.skipped_reasons}")
    print(f"Prompt：{spec.design.frozen_prompt}")
    _write_semantic_preview(spec, scene, settings)
    target = next(room for room in spec.structure.rooms if room.is_target)
    (OUTPUT_DIR / f"freeze-{target.id}.json").write_text(json.dumps({
        "scene_room_type": scene.room_type,
        "structure_room_id": target.id,
        "camera": scene.camera_params,
        "furniture": [
            {
                "slot_id": item.slot_id, "name": item.name,
                "category": item.required_category, "asset_id": item.asset_id,
                "center": [item.world_x_mm, item.world_z_mm],
                "size": [item.width_mm, item.depth_mm, item.height_mm],
                "orientation_deg": item.orientation_deg,
            }
            for item in spec.design.furniture_instances
        ],
        "skipped": context.layout.skipped_reasons,
        "appearance_plan": [
            item.model_dump(mode="json") for item in spec.design.appearance_delivery_plan
        ],
        "prompt": spec.design.frozen_prompt,
    }, ensure_ascii=False, indent=2), "utf-8")
    return {
        "prompt": spec.design.frozen_prompt,
        "negative_prompt": spec.design.frozen_negative_prompt,
    }


def _write_semantic_preview(spec, scene, settings) -> None:
    """不调模型：按冻结相机在本机画一张语义控制图，便于先看机位与家具体积。"""
    from app.core.storage import build_design_model_storage
    from app.domains.rendering import pipeline as pipeline_module
    from app.domains.scenes.rehydration import (
        furniture_layout_from_scene_spec_v2,
        spatial_model_from_scene_spec_v2,
    )

    storage = (
        build_design_model_storage(settings)
        if settings.design_model_storage_bucket
        else build_storage(settings)
    )
    meshes = pipeline_module._load_furniture_meshes_from_storage(storage, spec)
    viewport = spec.presentation.viewport_contract
    target = next(room for room in spec.structure.rooms if room.is_target)
    width, height = spec.metadata.input_contract.size_contract.provider_input
    png = render_room_semantic(
        spatial_model_from_scene_spec_v2(spec),
        scene.room_type,
        width=width,
        height=height,
        room_id=target.id,
        camera_xy=viewport.camera_xy,
        furniture_layout=furniture_layout_from_scene_spec_v2(spec),
        camera_eye_height_m=viewport.eye_mm.y / 1000,
        camera_target_height_m=viewport.target_mm.y / 1000,
        camera_fov_horizontal_deg=viewport.fov_horizontal_deg,
        furniture_meshes=meshes or None,
    )
    if png:
        out = OUTPUT_DIR / f"preview-{target.id}.png"
        out.write_bytes(png)
        print(f"语义预览（含 {len(meshes)} 件真实网格）：{out}")


def _summary(db: Session, job_id: str, settings) -> dict:
    storage = build_storage(settings)
    db.expire_all()
    job = db.get(db_models.RenderJob, job_id)
    result = {"job_id": job_id, "job_status": job.status, "scenes": []}
    for scene in job.scenes:
        entry = {
            "scene_id": scene.id,
            "status": scene.status,
            "failure_code": scene.failure_code,
            "failure_reason": scene.failure_reason,
            "attempts": [
                {
                    "type": a.attempt_type, "no": a.attempt_no, "status": a.status,
                    "model": a.model_name, "duration_ms": a.duration_ms,
                    "error_code": a.error_code,
                }
                for a in sorted(scene.attempts, key=lambda a: a.attempt_no)
            ],
            "assets": [],
            "control_maps": [],
        }
        for asset in sorted(scene.assets, key=lambda a: a.id):
            url = storage.signed_url(asset.object_path, 3600) if asset.object_path else None
            entry["assets"].append({
                "id": asset.id, "variant": asset.variant, "status": asset.status,
                "selected": asset.id == scene.selected_asset_id, "url": url or asset.image_url,
            })
            for sent in (asset.provenance_manifest_json or {}).get("control_maps_sent") or []:
                path = sent.get("object_path")
                if path and all(m.get("object_path") != path for m in entry["control_maps"]):
                    entry["control_maps"].append({
                        "role": sent.get("role"), "object_path": path,
                        "url": storage.signed_url(path, 3600),
                    })
        result["scenes"].append(entry)
    return result


def _download(db: Session, job_id: str, settings) -> Path:
    """把效果图与控制图从对象存储读到 runs/render-doc/<job_id>/，便于离线比对。"""
    storage = build_storage(settings)
    job = db.get(db_models.RenderJob, job_id)
    if job is None:
        sys.exit(f"没有任务 {job_id}")
    folder = OUTPUT_DIR / job_id
    folder.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}
    for scene in job.scenes:
        for asset in scene.assets:
            if asset.object_path:
                paths[f"result-{asset.variant}-{asset.id[:8]}"] = asset.object_path
            for sent in (asset.provenance_manifest_json or {}).get("control_maps_sent") or []:
                if sent.get("object_path"):
                    name = f"control-{sent.get('order') or 0:02}-{sent.get('role')}"
                    paths[name] = sent["object_path"]
    for name, path in sorted(paths.items()):
        body = storage.open_object(path).body
        try:
            data = body.read() if hasattr(body, "read") else bytes(body)
        finally:
            close = getattr(body, "close", None)
            if callable(close):
                close()
        suffix = Path(path).suffix or ".png"
        (folder / f"{name}{suffix}").write_bytes(data)
    print(f"已下载 {len(paths)} 张图到 {folder}")
    return folder


def _assets(db: Session, args: argparse.Namespace) -> None:
    """列出已上架设计资产：尺寸、风格绑定、是否有控制网格/外观图（排查资产问题用）。"""
    from app.domains.design_assets.active_artifacts import resolve_asset_binding_snapshot
    from app.domains.design_assets.models import DesignAsset, DesignAssetStyleBinding

    query = select(DesignAsset).where(
        DesignAsset.tenant_id == args.tenant,
        DesignAsset.deleted_at.is_(None),
        DesignAsset.status == "active",
    )
    if args.category:
        query = query.where(DesignAsset.semantic_category == args.category)
    rows = []
    for asset in db.scalars(query.order_by(DesignAsset.semantic_category, DesignAsset.code)):
        snapshot = resolve_asset_binding_snapshot(db, asset)
        styles = db.scalars(
            select(DesignAssetStyleBinding.style_template_id).where(
                DesignAssetStyleBinding.design_asset_id == asset.id,
                DesignAssetStyleBinding.deleted_at.is_(None),
            )
        ).all()
        keys = sorted(f"{p}/{v}" for p, v in snapshot.artifacts)
        rows.append({
            "id": asset.id, "code": asset.code, "name": asset.name,
            "category": asset.semantic_category,
            "size_mm": [asset.width_mm, asset.depth_mm, asset.height_mm],
            "default_orientation_deg": asset.default_orientation_deg,
            "forward_axis": asset.canonical_forward_axis,
            "canonical_bounds": asset.canonical_bounds_json,
            "rooms": asset.applicable_room_type_codes_json, "styles": list(styles),
            "artifacts": keys,
        })
        print(f"{asset.semantic_category:16} {asset.code:28} {asset.id} "
              f"{asset.width_mm}×{asset.depth_mm}×{asset.height_mm} styles={len(styles)} "
              f"{'网格' if 'ai_control/default' in keys else '无网格'}")
    out = OUTPUT_DIR / "assets.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=2, default=str), "utf-8")
    print(f"共 {len(rows)} 个；明细：{out}")


def _asset_files(db: Session, args: argparse.Namespace, settings) -> None:
    """下载一个资产当前生效派生任务的全部产物（GLB 与外观图）。"""
    from app.core.storage import build_design_model_storage
    from app.domains.design_assets.active_artifacts import resolve_asset_binding_snapshot
    from app.domains.design_assets.models import DesignAsset

    asset = db.get(DesignAsset, args.asset)
    if asset is None:
        sys.exit(f"没有资产 {args.asset}")
    storage = (
        build_design_model_storage(settings)
        if settings.design_model_storage_bucket
        else build_storage(settings)
    )
    snapshot = resolve_asset_binding_snapshot(db, asset)
    folder = OUTPUT_DIR / f"asset-{asset.code}"
    folder.mkdir(parents=True, exist_ok=True)
    for (purpose, variant), artifact in sorted(snapshot.artifacts.items()):
        body = storage.open_object(artifact.object_path).body
        try:
            data = body.read() if hasattr(body, "read") else bytes(body)
        finally:
            close = getattr(body, "close", None)
            if callable(close):
                close()
        suffix = Path(artifact.object_path).suffix or ".bin"
        (folder / f"{purpose}-{variant}{suffix}").write_bytes(data)
    print(f"已下载 {len(snapshot.artifacts)} 个产物到 {folder}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument(
        "mode", choices=["rooms", "freeze", "render", "fetch", "assets", "asset-files"]
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--document", help="方案文档 JSON 路径")
    source.add_argument("--plan-id", help="从 plan_documents 读取该户型最近保存的文档")
    parser.add_argument("--room", help="方案文档中的房间 ID（rooms 模式可列出）")
    parser.add_argument("--style", help="风格 code 或 ID；缺省取第一个启用风格")
    parser.add_argument("--camera", help='覆盖自动机位：{"eye":[x,y],"target":[x,y],'
                        '"eye_height_mm":1400,"target_height_mm":1100,"fov_horizontal_deg":70}')
    parser.add_argument("--user-id")
    parser.add_argument("--tenant", default=DEFAULT_TENANT_ID)
    parser.add_argument("--job", help="fetch 模式：下载该任务的效果图与控制图")
    parser.add_argument("--category", help="assets 模式：只列该标准类别")
    parser.add_argument("--asset", help="asset-files 模式：资产 ID")
    args = parser.parse_args()
    if args.mode in {"assets", "asset-files"}:
        if args.mode == "asset-files" and not args.asset:
            parser.error("asset-files 需要 --asset")
    elif args.mode == "fetch":
        if not args.job:
            parser.error("fetch 需要 --job")
    elif not (args.document or args.plan_id):
        parser.error("需要 --document 或 --plan-id")
    elif args.mode != "rooms" and not args.room:
        parser.error("freeze/render 需要 --room")

    settings = get_settings()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with SessionLocal() as db:
        if args.mode == "assets":
            _assets(db, args)
            return
        if args.mode == "asset-files":
            _asset_files(db, args, settings)
            return
        if args.mode == "fetch":
            _download(db, args.job, settings)
            return
        if args.mode == "rooms":
            _rooms(db, args)
            return
        document = _load_document(db, args)
        job, scene, style, context = _create_job(db, args, document)
        frozen = _print_frozen(db, job, scene, style, context, settings)
        if args.mode == "freeze":
            db.rollback()
            print("freeze 模式：已回滚，未写入数据库")
            return
        db.commit()
        job_id = job.id
    print(f"已建单 {job_id}，开始同步渲染（不经队列、不扣配额）…")
    from app.workers.tasks import _run_render_job_pipeline

    started = perf_counter()
    _run_render_job_pipeline(job_id, settings)
    elapsed = perf_counter() - started
    with SessionLocal() as db:
        result = _summary(db, job_id, settings)
        _download(db, job_id, settings)
    result.update({"elapsed_s": round(elapsed, 1), "room": args.room, **frozen})
    out = OUTPUT_DIR / f"{job_id}.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps({k: v for k, v in result.items() if k not in {"prompt", "negative_prompt"}},
                     ensure_ascii=False, indent=2))
    print(f"耗时 {elapsed:.1f}s；完整结果：{out}")


if __name__ == "__main__":
    main()
