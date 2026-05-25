from sqlalchemy import select

from app.db import models as db_models
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
from tests.api.test_render_job_routes import (
    admin_auth_headers,
    build_render_job_route_context,
    create_render_job,
    login_with_openid,
    user_auth_headers,
)


def test_admin_dashboard_summary_returns_aggregated_metrics() -> None:
    context = build_render_job_route_context()

    try:
        first_session = login_with_openid(context.client, "mock-openid-dashboard-001")
        second_session = login_with_openid(context.client, "mock-openid-dashboard-002")
        first_job = create_render_job(context.client, first_session)
        second_job = create_render_job(context.client, second_session)

        with context.session_factory() as session:
            succeeded_job = session.get(db_models.RenderJob, first_job["id"])
            failed_job = session.get(db_models.RenderJob, second_job["id"])
            assert succeeded_job is not None
            assert failed_job is not None
            succeeded_job.status = RenderJobStatus.SUCCEEDED.value
            failed_job.status = RenderJobStatus.FAILED.value
            failed_job.failure_summary = "主卧渲染失败"

            failed_scenes = session.scalars(
                select(db_models.RenderScene).where(
                    db_models.RenderScene.render_job_id == failed_job.id
                )
            ).all()
            for scene in failed_scenes:
                scene.status = RenderSceneStatus.FAILED.value
                scene.failure_reason = "供应商超时"

            disabled_template = session.get(db_models.StyleTemplate, "style-light-luxury")
            assert disabled_template is not None
            disabled_template.enabled = False
            session.commit()

        first_lead_response = context.client.post(
            f"/api/v1/render-jobs/{first_job['id']}/leads",
            headers=user_auth_headers(first_session),
            json={
                "phone": "13900000001",
                "contact_name": "张三",
                "city": "上海",
                "note": "喜欢现代风",
            },
        )
        second_lead_response = context.client.post(
            f"/api/v1/render-jobs/{second_job['id']}/leads",
            headers=user_auth_headers(second_session),
            json={
                "phone": "13900000002",
                "contact_name": "李四",
                "city": "杭州",
                "note": "需要预算沟通",
            },
        )
        assert first_lead_response.status_code == 201
        assert second_lead_response.status_code == 201
        update_response = context.client.patch(
            f"/api/v1/admin/leads/{second_lead_response.json()['id']}",
            headers=admin_auth_headers(context.client),
            json={"status": "contacted", "follow_up_note": "已电话沟通"},
        )
        assert update_response.status_code == 200

        response = context.client.get(
            "/api/v1/admin/dashboard/summary",
            headers=admin_auth_headers(context.client),
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["task_counts"]["SUCCEEDED"] == 1
        assert payload["task_counts"]["FAILED"] == 1
        assert payload["failed_scene_count"] == 2
        assert payload["lead_counts"]["total"] == 2
        assert payload["lead_counts"]["by_status"]["new"] == 1
        assert payload["lead_counts"]["by_status"]["contacted"] == 1
        assert payload["enabled_style_count"] == 2
        assert payload["api_health"] == {
            "status": "ok",
            "message": "后端聚合指标可用",
        }
        assert [job["id"] for job in payload["recent_render_jobs"]] == [
            second_job["id"],
            first_job["id"],
        ]
        assert [lead["id"] for lead in payload["recent_leads"]] == [
            second_lead_response.json()["id"],
            first_lead_response.json()["id"],
        ]
    finally:
        from app.main import app

        context.restore_delay()
        app.dependency_overrides.clear()


def test_admin_dashboard_summary_requires_admin_token() -> None:
    context = build_render_job_route_context()

    try:
        response = context.client.get("/api/v1/admin/dashboard/summary")

        assert response.status_code == 401
    finally:
        from app.main import app

        context.restore_delay()
        app.dependency_overrides.clear()
