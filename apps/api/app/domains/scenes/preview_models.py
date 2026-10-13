"""编辑器 3D 预览的通用家具模型下发（小程序户型编辑器）。

编辑器阶段尚未选择风格，只下发未绑定任何风格的通用资产；生成效果图时由
`plan_assets.bind_layout_assets` 按所选风格重新挑选，两者可以不同。
网格为小程序轻量预览 `preview_lod2`，签名 URL 短时有效，小程序按 content_hash 缓存。
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.core.storage import Storage
from app.domains.rendering.schemas import (
    PlanFurnitureModel,
    PlanFurnitureModelRequest,
    PlanFurnitureModelResponse,
)
from app.domains.scenes.document_layout import CATEGORY_MAPPINGS
from app.domains.scenes.plan_assets import PreviewItem, select_generic_preview_models

PREVIEW_URL_EXPIRES_SECONDS = 900


def preview_furniture_models(
    db_session: Session,
    storage: Storage,
    *,
    tenant_id: str,
    request: PlanFurnitureModelRequest,
) -> PlanFurnitureModelResponse:
    items = [
        PreviewItem(
            key=item.key,
            required_category=mapping.required_category,
            width_mm=item.width_mm,
            depth_mm=item.depth_mm,
            height_mm=item.height_mm,
            room_type_code=item.room_type,
        )
        for item in request.items
        if (mapping := CATEGORY_MAPPINGS.get(item.category_id)) is not None
    ]
    selected = select_generic_preview_models(db_session, tenant_id=tenant_id, items=items)
    models: list[PlanFurnitureModel] = []
    for item in request.items:
        picked = selected.get(item.key)
        if picked is None:
            models.append(PlanFurnitureModel(key=item.key, status="unavailable"))
            continue
        asset, artifact = picked
        try:
            url = storage.signed_url(artifact.object_path, PREVIEW_URL_EXPIRES_SECONDS)
        except Exception as error:  # noqa: BLE001 - 单件签名失败只让该件退回参数化模型。
            log_event(
                "plan.furniture_model.sign_failed",
                error_code=type(error).__name__,
                asset_id=asset.id,
            )
            models.append(PlanFurnitureModel(key=item.key, status="unavailable"))
            continue
        models.append(
            PlanFurnitureModel(
                key=item.key,
                status="resolved",
                asset_id=asset.id,
                content_hash=artifact.content_hash,
                url=url,
                byte_size=artifact.byte_size,
                default_orientation_deg=float(asset.default_orientation_deg or 0.0),
            )
        )
    return PlanFurnitureModelResponse(
        models=models, url_expires_in_seconds=PREVIEW_URL_EXPIRES_SECONDS
    )
