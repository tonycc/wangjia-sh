"""补充类别经过实际 prepare、任务冻结和 worker 读回，夹具不替代实模验收。"""

from copy import deepcopy

import pytest

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.domains.rendering.binding_preparation import BindingPreparationService
from app.domains.rendering.pipeline import _layout_from_spec
from app.domains.scenes.service import SceneSpecSnapshotService
from tests.domains.design_assets._ready_asset import seed_ready_asset
from tests.domains.rendering.test_supplemental_generation import CASES
from tests.domains.scenes.test_scene_spec_freezing import _orm_scenes
from tests.domains.test_render_job_creation import build_service, prepared_create_request
from tests.domains.test_render_job_creation import db_session as db_session
from tests.domains.test_render_job_creation import user as user
from tests.helpers.ai_models import seed_default_ai_model


@pytest.mark.parametrize("code,label", CASES)
def test_optional_category_actual_prepare_job_and_worker(db_session, user, code, label):
    seed_default_ai_model(db_session)
    seed_ready_asset(
        db_session,
        tenant_id=DEFAULT_TENANT_ID,
        asset_id=code,
        code=code,
        name=code,
        semantic_category=code,
        width_mm=600,
        depth_mm=350,
        height_mm=800,
        default_orientation_deg=90,
    )
    service, _ = build_service(db_session)
    request = prepared_create_request(db_session, service, user.id)
    structure = db_session.get(db_models.StructureSnapshot, request.structure_snapshot_id)
    rooms = deepcopy(structure.rooms)
    room = next(r for r in rooms if str(r["roomId"]) == request.structure_room_ids[0])
    room["roomType"] = room["name"] = label
    structure.rooms = rooms
    db_session.commit()
    snapshot, token = BindingPreparationService(db_session).prepare(
        user_id=user.id,
        tenant_id=DEFAULT_TENANT_ID,
        structure_snapshot_id=structure.id,
        style_template_id=request.style_template_id,
        structure_room_ids=request.structure_room_ids,
    )
    selected = [
        r
        for r in snapshot.slot_bindings_json
        if r.get("supplemental_generation") and r["selected_in_layout"]
    ]
    assert len(selected) == 1
    frozen = selected[0]
    assert frozen["design_asset_id"] == code
    request = request.model_copy(
        update={
            "binding_preparation_token": token,
            "room_cameras": [
                c.model_copy(update={"eye_height_mm": 1800, "target_height_mm": 1800})
                for c in request.room_cameras
            ],
        }
    )
    job = service.create_render_job(user.id, request, tenant_id=DEFAULT_TENANT_ID)
    scene = _orm_scenes(db_session, job.id)[0]
    spec = SceneSpecSnapshotService(db_session).load_spec(
        tenant_id=DEFAULT_TENANT_ID,
        snapshot_id=scene.scene_spec_snapshot_id,
    )
    item = next(i for i in _layout_from_spec(spec).items if i.slot_id == frozen["slot_id"])
    assert item.asset_id == code
    dimensions = frozen["supplemental_generation"]
    assert (item.width_mm, item.depth_mm, item.height_mm) == (
        dimensions["width_mm"],
        dimensions["depth_mm"],
        dimensions["height_mm"],
    )
