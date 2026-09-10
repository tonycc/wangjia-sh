from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.session import get_db_session
from app.domains.rendering.schemas import RenderJobStatus
from app.domains.rendering.state_machine import ACTIVE_RENDER_JOB_STATUSES
from app.main import app
from tests.api.test_user_render_job_routes import (
    client as client,
)
from tests.api.test_user_render_job_routes import (
    login,
    user_auth_headers,
)

SUMMARY_URL = "/api/v1/users/me/render-jobs/space-summary"
SUMMARY_QUERY = {
    "structure_snapshot_id": "summary-snapshot",
    "style_template_id": "style-modern-minimal",
}
BASE_TIME = datetime(2026, 9, 10, tzinfo=UTC)


@pytest.fixture
def db_session(client: TestClient) -> Generator[Session, None, None]:
    sessions = app.dependency_overrides[get_db_session]()
    session = next(sessions)
    floorplan = db_models.FloorPlanSnapshot(
        id="summary-plan",
        source_plan_id="summary-source-plan",
        city="测试城市",
        community_name="测试小区",
        name="测试户型",
        area_square_meters=80,
        room_summary="两室一厅",
    )
    session.add(floorplan)
    for snapshot_id in ("summary-snapshot", "old-snapshot"):
        session.add(db_models.StructureSnapshot(
            id=snapshot_id,
            floor_plan_snapshot_id=floorplan.id,
            rooms=[{"id": "living"}, {"id": "bedroom"}],
        ))
    session.commit()
    try:
        yield session
    finally:
        sessions.close()


def seed_job(
    db_session: Session,
    user_id: str,
    job_id: str,
    *,
    rooms: tuple[str, ...] = ("living",),
    status: RenderJobStatus = RenderJobStatus.SUCCEEDED,
    snapshot_id: str = "summary-snapshot",
    style_id: str = "style-modern-minimal",
    age: int = 0,
) -> db_models.RenderJob:
    timestamp = BASE_TIME - timedelta(minutes=age)
    job = db_models.RenderJob(
        id=job_id,
        tenant_id=DEFAULT_TENANT_ID,
        user_id=user_id,
        floor_plan_snapshot_id="summary-plan",
        structure_snapshot_id=snapshot_id,
        style_template_id=style_id,
        status=status.value,
        created_at=timestamp,
        updated_at=timestamp,
        renderer_config_snapshot_json={"quality_gate": {"q2_mode": "shadow"}},
    )
    for room_id in rooms:
        scene = db_models.RenderScene(
            id=f"{job_id}-{room_id}",
            structure_room_id=room_id,
            room_type=room_id,
            status=(
                "SUCCEEDED" if status == RenderJobStatus.SUCCEEDED
                else "FAILED" if status in {RenderJobStatus.FAILED, RenderJobStatus.EXPIRED}
                else "PENDING"
            ),
            camera_params={"eye_x_mm": 1000, "target_x_mm": 2000},
        )
        job.scenes.append(scene)
    db_session.add(job)
    db_session.commit()
    return job


def get_summary(client: TestClient, user: dict, **query: str) -> dict:
    response = client.get(
        SUMMARY_URL,
        headers=user_auth_headers(user),
        params={**SUMMARY_QUERY, **query},
    )
    assert response.status_code == 200
    return response.json()


def test_summary_requires_wechat_session(client: TestClient) -> None:
    assert client.get(SUMMARY_URL, params=SUMMARY_QUERY).status_code == 401


@pytest.mark.parametrize("query", [
    {},
    {"structure_snapshot_id": "", "style_template_id": "style-modern-minimal"},
    {"structure_snapshot_id": "summary-snapshot", "style_template_id": ""},
])
def test_summary_rejects_missing_scope(client: TestClient, query: dict) -> None:
    user = login(client)
    response = client.get(SUMMARY_URL, headers=user_auth_headers(user), params=query)
    assert response.status_code == 422


def test_summary_isolates_user_snapshot_and_style(
    client: TestClient, db_session: Session,
) -> None:
    user = login(client, "summary-owner")
    other = login(client, "summary-other")
    seed_job(db_session, user["user_id"], "current-job", age=10)
    seed_job(db_session, other["user_id"], "other-user-job", status=RenderJobStatus.QUEUED)
    seed_job(db_session, user["user_id"], "old-snapshot-job", snapshot_id="old-snapshot")
    seed_job(db_session, user["user_id"], "old-style-job", style_id="style-warm-wood")

    payload = get_summary(client, user)

    assert [job["id"] for job in payload["jobs"]] == ["current-job"]
    assert payload["structure_snapshot_id"] == "summary-snapshot"
    assert payload["style_template_id"] == "style-modern-minimal"
    assert payload["active_job_ids"] == []
    unknown = get_summary(client, user, structure_snapshot_id="unknown-snapshot")
    assert unknown["jobs"] == []
    assert unknown["active_job_ids"] == []


def test_summary_returns_empty_for_another_users_private_snapshot(
    client: TestClient, db_session: Session,
) -> None:
    owner = login(client, "summary-private-owner")
    other = login(client, "summary-private-other")
    snapshot = db_session.get(db_models.StructureSnapshot, "summary-snapshot")
    snapshot.created_by_user_id = owner["user_id"]
    seed_job(db_session, owner["user_id"], "private-job", status=RenderJobStatus.RENDERING)

    payload = get_summary(client, other)

    assert payload["jobs"] == []
    assert payload["active_job_ids"] == []


def test_summary_returns_latest_scene_per_room_without_old_success_fallback(
    client: TestClient, db_session: Session,
) -> None:
    user = login(client)
    seed_job(db_session, user["user_id"], "whole-home", rooms=("living", "bedroom"), age=10)
    latest = seed_job(db_session, user["user_id"], "latest-living", status=RenderJobStatus.FAILED)
    latest.scenes[0].failure_code = "provider_timeout"
    latest.scenes[0].failure_origin = "provider"
    db_session.commit()

    payload = get_summary(client, user)

    assert [(job["id"], [scene["structure_room_id"] for scene in job["scenes"]])
            for job in payload["jobs"]] == [
        ("latest-living", ["living"]), ("whole-home", ["bedroom"]),
    ]
    scene = payload["jobs"][0]["scenes"][0]
    assert scene["status"] == "FAILED"
    assert scene["failure_origin"] == "provider"
    assert scene["camera_params"]["eye_x_mm"] == 1000
    assert "structure_snapshot" not in payload["jobs"][0]
    assert "renderer_config_snapshot" not in payload["jobs"][0]
    assert "user_id" not in payload["jobs"][0]


def test_summary_retains_all_active_jobs_even_when_newer_terminal_scene_wins(
    client: TestClient, db_session: Session,
) -> None:
    user = login(client)
    for index, status in enumerate(RenderJobStatus):
        seed_job(
            db_session, user["user_id"], f"status-{status.value}",
            status=status,
            rooms=() if status == RenderJobStatus.CREATED else ("living",),
            age=index + 1,
        )
    seed_job(db_session, user["user_id"], "latest-terminal", status=RenderJobStatus.FAILED)
    # 另一个空间进行中也必须参与互斥，不只返回当前房间的活动状态。
    seed_job(db_session, user["user_id"], "bedroom-active", rooms=("bedroom",),
             status=RenderJobStatus.RENDERING)

    payload = get_summary(client, user)

    assert set(payload["active_job_ids"]) == {
        *(f"status-{status.value}" for status in ACTIVE_RENDER_JOB_STATUSES),
        "bedroom-active",
    }
    assert {job["id"] for job in payload["jobs"]} == {"latest-terminal", "bedroom-active"}


def test_summary_preserves_selected_asset_delivery_and_shadow_status(
    client: TestClient, db_session: Session,
) -> None:
    user = login(client)
    job = seed_job(db_session, user["user_id"], "result-job")
    scene = job.scenes[0]
    for status in ("selected", "rejected"):
        scene.assets.append(db_models.RenderAsset(
            id=f"asset-{status}",
            image_url=f"https://images.test/{status}.png",
            width=1024,
            height=768,
            status=status,
            variant="ai_primary",
        ))
    scene.selected_asset_id = "asset-selected"
    db_session.commit()

    summary_scene = get_summary(client, user)["jobs"][0]["scenes"][0]
    detail = client.get("/api/v1/render-jobs/result-job", headers=user_auth_headers(user))

    assert detail.status_code == 200
    assert summary_scene == detail.json()["scenes"][0]
    assert [asset["id"] for asset in summary_scene["assets"]] == ["asset-selected"]
    assert summary_scene["result_state"] == "ai_result"
    assert summary_scene["shadow_quality"]["status"] == "pending"


def test_summary_queries_only_latest_room_details_and_has_no_history_cutoff(
    client: TestClient, db_session: Session,
) -> None:
    user = login(client)
    seed_job(db_session, user["user_id"], "old-bedroom", rooms=("bedroom",), age=100)
    for index in range(30):
        seed_job(db_session, user["user_id"], f"living-{index:02}", age=index)
    statements: list[str] = []

    def record_sql(_connection, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", record_sql)
    try:
        payload = get_summary(client, user)
    finally:
        event.remove(engine, "before_cursor_execute", record_sql)

    assert {job["id"] for job in payload["jobs"]} == {"living-00", "old-bedroom"}
    # 最新场景、任务、资产、活动任务各一次，未绑定 SceneSpec 时不读取其详情。
    rendering_reads = [statement for statement in statements
                       if statement.lstrip().startswith("SELECT")
                       and any(f"FROM {table}" in statement for table in (
                           "render_jobs", "render_scenes", "render_assets",
                           "scene_spec_snapshots", "render_quality_reports",
                       ))]
    assert len(rendering_reads) == 4


def test_summary_uses_stable_tiebreaker_for_equal_job_timestamps(
    client: TestClient, db_session: Session,
) -> None:
    user = login(client)
    seed_job(db_session, user["user_id"], "job-a", status=RenderJobStatus.SUCCEEDED)
    seed_job(db_session, user["user_id"], "job-b", status=RenderJobStatus.FAILED)

    payload = get_summary(client, user)

    assert [job["id"] for job in payload["jobs"]] == ["job-b"]
