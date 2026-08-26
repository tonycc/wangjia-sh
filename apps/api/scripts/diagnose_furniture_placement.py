#!/usr/bin/env python3
"""家具摆放 / 3D 预览错乱自动排查（默认只读）。

对比 layout → 已有 preview manifest →（可选）已冻结 SceneSpec，输出可机器解析的
findings，用于 UAT 或线上问题定位。默认**不**调用 ensure/编译，避免诊断副作用修复现场。

典型用法（在 apps/api 目录）：

```sh
uv run python scripts/diagnose_furniture_placement.py \\
  --snapshot-id <structure_snapshot_id> \\
  --room-id <structure_room_id> \\
  --style-template-id <style_id> \\
  --job-id <render_job_id> \\
  --fail-on-warning
```

若需主动重建缺失/陈旧 preview（会写对象存储与数据库），追加 ``--refresh-preview``。

检查项：
  - layout.override_stale（结构变更致用户覆盖失效）
  - layout 与免费 preview manifest 家具 proxy 世界坐标是否一致
  - manifest 绑定是否含非零 default_orientation_deg（客户端须叠加旋转）
  - unresolved / skipped 家具
  - （可选）prepare 是否成功
  - （可选）冻结 SceneSpec 与 layout revision / 坐标是否一致
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.core.storage import build_design_model_storage, build_storage  # noqa: E402
from app.core.tenancy import DEFAULT_TENANT_ID  # noqa: E402
from app.db import models as db_models  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.domains.floorplans.service import FloorPlanService  # noqa: E402
from app.domains.scene_compiler.models import CompiledSceneArtifact  # noqa: E402
from app.domains.scene_compiler.schemas import (  # noqa: E402
    ARTIFACT_KIND_PREVIEW,
    PreviewManifestV1,
)
from app.domains.scene_compiler.service import SceneCompilerService  # noqa: E402

FindingSeverity = Literal["info", "warning", "error"]


@dataclass
class Finding:
    severity: FindingSeverity
    code: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
            "details": self.details,
        }


def _layout_world_position(
    origin_world_x: float,
    origin_world_y: float,
    x_mm: float,
    y_mm: float,
    orientation_deg: float,
) -> dict[str, float]:
    # 平面 y → 世界 Z（与 SceneSpec / manifest 一致）
    return {
        "world_x_mm": origin_world_x + x_mm,
        "world_z_mm": origin_world_y + y_mm,
        "orientation_deg": orientation_deg,
    }


def _compare_positions(
    expected: dict[str, float],
    actual: dict[str, float],
    *,
    tolerance_mm: float = 1.0,
    tolerance_deg: float = 0.5,
) -> list[str]:
    mismatches: list[str] = []
    for key, tol in (
        ("world_x_mm", tolerance_mm),
        ("world_z_mm", tolerance_mm),
        ("orientation_deg", tolerance_deg),
    ):
        delta = abs(expected[key] - actual[key])
        if delta > tol:
            mismatches.append(f"{key}: expected={expected[key]} actual={actual[key]} delta={delta}")
    return mismatches


def _compare_layout_to_manifest_nodes(
    layout_rooms: list[Any],
    manifest_nodes: list[Any],
    *,
    room_id: str | None = None,
) -> list[Finding]:
    findings: list[Finding] = []
    nodes_by_slot: dict[str, Any] = {}
    for node in manifest_nodes:
        if getattr(node, "kind", None) != "furniture_proxy":
            continue
        slot = node.semantic_id or (node.extras or {}).get("semantic_id")
        if slot:
            nodes_by_slot[str(slot)] = node

    layout_slot_ids: set[str] = set()
    for room in layout_rooms:
        if room_id is not None and room.room_id != room_id:
            continue
        for item in room.items:
            layout_slot_ids.add(item.slot_id)

    manifest_slot_ids = set(nodes_by_slot.keys())
    missing_in_manifest = sorted(layout_slot_ids - manifest_slot_ids)
    extra_in_manifest = sorted(manifest_slot_ids - layout_slot_ids)
    if missing_in_manifest:
        findings.append(
            Finding(
                severity="warning",
                code="manifest_missing_furniture_node",
                message="layout 中的家具未出现在 preview manifest furniture_proxy",
                details={"room_id": room_id, "slot_ids": missing_in_manifest},
            )
        )
    if extra_in_manifest:
        findings.append(
            Finding(
                severity="warning",
                code="manifest_extra_furniture_node",
                message="preview manifest 含 layout 中已不存在的 furniture_proxy",
                details={"room_id": room_id, "slot_ids": extra_in_manifest},
            )
        )

    for room in layout_rooms:
        if room_id is not None and room.room_id != room_id:
            continue
        for item in room.items:
            node = nodes_by_slot.get(item.slot_id)
            if node is None:
                continue
            expected = _layout_world_position(
                room.origin_world_x,
                room.origin_world_y,
                item.x_mm,
                item.y_mm,
                item.orientation_deg,
            )
            actual = {
                "world_x_mm": float(node.world_x_mm),
                "world_z_mm": float(node.world_z_mm),
                "orientation_deg": float(node.orientation_deg or 0.0),
            }
            mismatches = _compare_positions(expected, actual)
            if mismatches:
                findings.append(
                    Finding(
                        severity="error",
                        code="layout_manifest_position_mismatch",
                        message=f"layout 与 preview manifest 家具坐标不一致: {item.slot_id}",
                        details={
                            "room_id": room.room_id,
                            "slot_id": item.slot_id,
                            "expected": expected,
                            "actual": actual,
                            "mismatches": mismatches,
                        },
                    )
                )
    return findings


def _compare_layout_to_frozen_spec(
    layout: Any,
    spec: dict[str, Any],
    *,
    room_id: str | None = None,
) -> list[Finding]:
    findings: list[Finding] = []
    design = spec.get("design") or {}
    if design.get("layout_revision") != layout.layout_revision:
        findings.append(
            Finding(
                severity="error",
                code="layout_revision_mismatch",
                message="冻结 SceneSpec layout_revision 与当前 layout 不一致（可能未 re-prepare）",
                details={
                    "layout_revision": layout.layout_revision,
                    "frozen_layout_revision": design.get("layout_revision"),
                },
            )
        )
    if design.get("layout_structure_hash") != layout.structure_hash:
        findings.append(
            Finding(
                severity="error",
                code="structure_hash_mismatch",
                message="冻结 SceneSpec structure_hash 与当前 layout 不一致",
                details={
                    "structure_hash": layout.structure_hash,
                    "frozen_structure_hash": design.get("layout_structure_hash"),
                },
            )
        )

    instances = design.get("furniture_instances") or []
    by_slot = {inst["slot_id"]: inst for inst in instances if "slot_id" in inst}
    layout_slot_ids: set[str] = set()
    for room in layout.rooms:
        if room_id is not None and room.room_id != room_id:
            continue
        for item in room.items:
            layout_slot_ids.add(item.slot_id)

    frozen_slot_ids = set(by_slot.keys())
    missing_in_spec = sorted(layout_slot_ids - frozen_slot_ids)
    extra_in_spec = sorted(frozen_slot_ids - layout_slot_ids)
    if missing_in_spec:
        findings.append(
            Finding(
                severity="error",
                code="layout_frozen_spec_slot_missing",
                message="layout 中的 slot 未出现在冻结 SceneSpec",
                details={
                    "room_id": room_id,
                    "slot_ids": missing_in_spec,
                },
            )
        )
    if extra_in_spec:
        findings.append(
            Finding(
                severity="error",
                code="layout_frozen_spec_slot_extra",
                message="冻结 SceneSpec 含 layout 中不存在的 slot",
                details={
                    "room_id": room_id,
                    "slot_ids": extra_in_spec,
                },
            )
        )

    for room in layout.rooms:
        if room_id is not None and room.room_id != room_id:
            continue
        for item in room.items:
            inst = by_slot.get(item.slot_id)
            if inst is None:
                continue
            expected = _layout_world_position(
                room.origin_world_x,
                room.origin_world_y,
                item.x_mm,
                item.y_mm,
                item.orientation_deg,
            )
            actual = {
                "world_x_mm": float(inst.get("world_x_mm", 0)),
                "world_z_mm": float(inst.get("world_z_mm", 0)),
                "orientation_deg": float(inst.get("orientation_deg", 0)),
            }
            mismatches = _compare_positions(expected, actual)
            if mismatches:
                findings.append(
                    Finding(
                        severity="error",
                        code="layout_frozen_spec_position_mismatch",
                        message=f"layout 与冻结 SceneSpec 家具坐标不一致: {item.slot_id}",
                        details={
                            "room_id": room.room_id,
                            "slot_id": item.slot_id,
                            "mismatches": mismatches,
                        },
                    )
                )
    return findings


def _load_existing_preview_manifest(
    session,  # noqa: ANN001
    *,
    tenant_id: str,
    structure_snapshot_id: str,
    room_id: str,
) -> tuple[str, PreviewManifestV1] | None:
    """只读加载已存在的 preview artifact，不编译、不写库。"""
    row = session.scalar(
        select(CompiledSceneArtifact)
        .join(
            db_models.SceneSpecSnapshot,
            CompiledSceneArtifact.scene_spec_snapshot_id
            == db_models.SceneSpecSnapshot.id,
        )
        .where(
            CompiledSceneArtifact.tenant_id == tenant_id,
            CompiledSceneArtifact.artifact_kind == ARTIFACT_KIND_PREVIEW,
            db_models.SceneSpecSnapshot.structure_snapshot_id == structure_snapshot_id,
            db_models.SceneSpecSnapshot.target_room_id == room_id,
        )
        .order_by(CompiledSceneArtifact.created_at.desc())
    )
    if row is None:
        return None
    manifest = PreviewManifestV1.model_validate(json.loads(row.manifest_canonical_json))
    return row.id, manifest


def collect_diagnosis(
    session,  # noqa: ANN001
    *,
    snapshot_id: str,
    user_id: str | None,
    tenant_id: str,
    room_id: str | None,
    style_template_id: str | None,
    job_id: str | None,
    refresh_preview: bool = False,
) -> dict[str, Any]:
    findings: list[Finding] = []
    floorplan = FloorPlanService(session, adapter=None, cache=None)
    layout = floorplan.get_structure_layout(
        snapshot_id, user_id=user_id, tenant_id=tenant_id
    )

    if layout.override_stale:
        findings.append(
            Finding(
                severity="warning",
                code="override_stale",
                message="用户布局覆盖已失效，服务端回退求解器布局；小程序若仍展示旧拖位会错乱",
                details={"structure_snapshot_id": snapshot_id},
            )
        )

    skipped_total = sum(len(room.skipped) for room in layout.rooms)
    if skipped_total:
        findings.append(
            Finding(
                severity="info",
                code="layout_skipped_items",
                message=f"求解器跳过 {skipped_total} 个家具槽位",
                details={
                    "rooms": [
                        {"room_id": r.room_id, "skipped": r.skipped}
                        for r in layout.rooms
                        if r.skipped
                    ]
                },
            )
        )

    preview_summary: dict[str, Any] | None = None
    if room_id:
        try:
            settings = get_settings()
            manifest: PreviewManifestV1 | None = None
            artifact_id: str | None = None
            reused: bool | None = None
            if refresh_preview:
                compiler = SceneCompilerService(
                    session,
                    storage=build_storage(settings),
                    settings=settings,
                    design_model_storage=build_design_model_storage(settings),
                )
                preview = compiler.ensure_room_preview_artifact(
                    user_id=user_id or "",
                    tenant_id=tenant_id,
                    structure_snapshot_id=snapshot_id,
                    room_id=room_id,
                )
                artifact_id = preview.artifact_id
                manifest = preview.manifest
                reused = preview.reused
            else:
                loaded = _load_existing_preview_manifest(
                    session,
                    tenant_id=tenant_id,
                    structure_snapshot_id=snapshot_id,
                    room_id=room_id,
                )
                if loaded is None:
                    findings.append(
                        Finding(
                            severity="warning",
                            code="preview_artifact_missing",
                            message=(
                                "未找到现有 preview artifact；诊断为只读模式。"
                                "若需重建请追加 --refresh-preview（会写库/对象存储）"
                            ),
                            details={
                                "structure_snapshot_id": snapshot_id,
                                "room_id": room_id,
                            },
                        )
                    )
                else:
                    artifact_id, manifest = loaded
                    reused = True

            if manifest is not None:
                preview_summary = {
                    "artifact_id": artifact_id,
                    "reused": reused,
                    "refreshed": refresh_preview,
                    "issue_count": len(manifest.issues),
                    "furniture_node_count": sum(
                        1 for n in manifest.nodes if n.kind == "furniture_proxy"
                    ),
                }
                findings.extend(
                    _compare_layout_to_manifest_nodes(
                        layout.rooms, manifest.nodes, room_id=room_id
                    )
                )
                nonzero_default = [
                    {
                        "slot_id": b.slot_id,
                        "default_orientation_deg": b.default_orientation_deg,
                        "design_asset_code": b.design_asset_code,
                    }
                    for b in manifest.furniture_bindings
                    if b.default_orientation_deg is not None
                    and abs(b.default_orientation_deg) > 0.01
                ]
                if nonzero_default:
                    findings.append(
                        Finding(
                            severity="warning",
                            code="default_orientation_deg_required",
                            message=(
                                "部分资产 default_orientation_deg≠0；客户端加载 preview_lod 时"
                                "须叠加该角度，否则易出现约 90° 错乱"
                            ),
                            details={"bindings": nonzero_default},
                        )
                    )
                unresolved = [
                    b.slot_id
                    for b in manifest.furniture_bindings
                    if b.status == "unresolved"
                ]
                if unresolved:
                    findings.append(
                        Finding(
                            severity="warning",
                            code="unresolved_furniture_bindings",
                            message="部分 slot 无就绪资产，3D 预览可能用占位块",
                            details={"slot_ids": unresolved},
                        )
                    )
                for issue in manifest.issues:
                    findings.append(
                        Finding(
                            severity="info",
                            code="manifest_compile_issue",
                            message=str(issue.message or issue.code),
                            details={
                                "code": issue.code,
                                "subject_id": issue.subject_id,
                            },
                        )
                    )
        except Exception as exc:  # noqa: BLE001
            findings.append(
                Finding(
                    severity="error",
                    code="preview_inspect_failed",
                    message=f"无法检查 preview manifest: {exc}",
                    details={"room_id": room_id, "refresh_preview": refresh_preview},
                )
            )

    prepare_summary: dict[str, Any] | None = None
    if style_template_id:
        try:
            from app.domains.rendering.binding_preparation import (  # noqa: PLC0415
                BindingPreparationError,
                BindingPreparationService,
            )

            prep = BindingPreparationService(session)
            room_ids = [room_id] if room_id else None
            snapshot, _token = prep.prepare(
                tenant_id=tenant_id,
                user_id=user_id or "",
                structure_snapshot_id=snapshot_id,
                style_template_id=style_template_id,
                structure_room_ids=room_ids,
            )
            prepare_summary = {
                "snapshot_id": snapshot.id,
                "expires_at": snapshot.expires_at.isoformat(),
                "layout_revision": snapshot.layout_revision,
                "slot_count": len(snapshot.slot_bindings_json or []),
            }
            if snapshot.layout_revision != layout.layout_revision:
                findings.append(
                    Finding(
                        severity="warning",
                        code="prepare_layout_revision_drift",
                        message="prepare 返回的 layout_revision 与 GET layout 不一致（竞态或缓存）",
                        details={
                            "layout_revision": layout.layout_revision,
                            "prepare_layout_revision": snapshot.layout_revision,
                        },
                    )
                )
        except BindingPreparationError as exc:
            findings.append(
                Finding(
                    severity="error",
                    code="prepare_failed",
                    message=str(exc),
                    details={"error_code": exc.code},
                )
            )
        except Exception as exc:  # noqa: BLE001
            findings.append(
                Finding(
                    severity="error",
                    code="prepare_failed",
                    message=str(exc),
                    details={},
                )
            )

    job_summary: dict[str, Any] | None = None
    if job_id:
        from sqlalchemy.orm import joinedload

        job = (
            session.query(db_models.RenderJob)
            .options(
                joinedload(db_models.RenderJob.scenes).joinedload(
                    db_models.RenderScene.scene_spec_snapshot
                )
            )
            .filter(db_models.RenderJob.id == job_id)
            .one_or_none()
        )
        if job is None:
            findings.append(
                Finding(
                    severity="error",
                    code="job_not_found",
                    message=f"render job {job_id} 不存在",
                    details={},
                )
            )
        else:
            job_summary = {"id": job.id, "status": job.status, "scene_count": len(job.scenes)}
            for scene in job.scenes:
                snap = scene.scene_spec_snapshot
                if snap is None or not snap.canonical_json:
                    continue
                spec = json.loads(snap.canonical_json)
                findings.extend(
                    _compare_layout_to_frozen_spec(
                        layout,
                        spec,
                        room_id=room_id or scene.structure_room_id,
                    )
                )

    return {
        "structure_snapshot_id": snapshot_id,
        "structure_hash": layout.structure_hash,
        "layout_revision": layout.layout_revision,
        "override_stale": layout.override_stale,
        "room_count": len(layout.rooms),
        "preview_summary": preview_summary,
        "prepare_summary": prepare_summary,
        "job_summary": job_summary,
        "findings": [f.to_dict() for f in findings],
        "finding_counts": {
            "error": sum(1 for f in findings if f.severity == "error"),
            "warning": sum(1 for f in findings if f.severity == "warning"),
            "info": sum(1 for f in findings if f.severity == "info"),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="家具摆放 / 3D 预览错乱自动排查")
    parser.add_argument("--snapshot-id", required=True, help="structure_snapshot_id")
    parser.add_argument(
        "--room-id",
        help="仅检查该 structure_room_id（默认只读已有 preview；见 --refresh-preview）",
    )
    parser.add_argument("--style-template-id", help="可选：试跑 prepare")
    parser.add_argument("--job-id", help="可选：对比已冻结 SceneSpec")
    parser.add_argument("--user-id", help="资源归属用户（默认从快照 created_by 推断）")
    parser.add_argument("--tenant-id", default=DEFAULT_TENANT_ID)
    parser.add_argument(
        "--refresh-preview",
        action="store_true",
        help="允许调用 ensure 重建 preview（写库/对象存储）；默认只读",
    )
    parser.add_argument(
        "--fail-on-warning",
        action="store_true",
        help="存在 warning 或 error 时非零退出",
    )
    args = parser.parse_args()

    session = SessionLocal()
    try:
        row = session.get(db_models.StructureSnapshot, args.snapshot_id)
        if row is None:
            print(json.dumps({"error": "structure_snapshot_not_found"}, ensure_ascii=False))
            return 2
        user_id = args.user_id or row.created_by_user_id
        report = collect_diagnosis(
            session,
            snapshot_id=args.snapshot_id,
            user_id=user_id,
            tenant_id=args.tenant_id,
            room_id=args.room_id,
            style_template_id=args.style_template_id,
            job_id=args.job_id,
            refresh_preview=args.refresh_preview,
        )
    finally:
        session.close()

    print(json.dumps(report, ensure_ascii=False, indent=2))
    counts = report["finding_counts"]
    if counts["error"] > 0:
        return 1
    if args.fail_on_warning and counts["warning"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
