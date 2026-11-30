from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import Tenant, TenantModuleAccess
from app.domains.quantity.models import QuantityExport, QuantitySyncFailure
from app.domains.quantity.service import QuantityService
from app.domains.quantity.su_schemas import SuQuantityPayload
from app.main import app


def test_tenant_can_list_read_update_and_compare_quantity_operations():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(Tenant(id="tenant-routes", code="tenant-routes", name="T", status="active"))
        db.add(
            TenantModuleAccess(
                id=str(uuid4()), tenant_id="tenant-routes", module_code="project", enabled=True
            )
        )
        payload = SuQuantityPayload.model_validate(
            {
                "protocol_version": 2,
                "idempotency_key": "route-model",
                "project": {"code": "XM-ROUTE", "name": "路由项目"},
                "model_key": "route-model",
                "source_version": "v1",
                "model_version_no": "2026.08.05-01",
                "update_content": "更新客厅墙面算量",
                "su_plugin_version": "wangjia-su/1.4.2",
                "design_id": "design-route-001",
                "design_name": "客厅方案 A",
                "file_size_kb": 2048,
                "checksum": "sha256:route-model",
                "extras": {"scene": "living", "layers": 3},
                "components": [
                    {
                        "code": "component-1",
                        "name": "组件",
                        "component_type": "cabinet",
                        "faces": [
                            {
                                "code": "face-1",
                                "material_tag": "paint",
                                "area_m2": 2.5,
                            }
                        ],
                        "parts": [
                            {
                                "code": "part-1",
                                "name": "部品",
                                "quantity": 1,
                                "unit": "套",
                                "material_tag": "wood",
                            }
                        ],
                    }
                ],
            }
        )
        ingested = QuantityService(db).ingest("tenant-routes", payload)
        operation = QuantityService(db).get_initial_operation_version(
            "tenant-routes", ingested["model_version_id"]
        )
        db.add(
            QuantityExport(
                id="export-route",
                tenant_id="tenant-routes",
                operation_version_id=operation.id,
                format="excel",
                template="simple",
                include_prices=False,
                created_by="operator-1",
            )
        )
        db.add(
            QuantitySyncFailure(
                id="failure-route",
                tenant_id="tenant-routes",
                project_code="XM-ROUTE",
                error_code="TRANSIENT_SYNC_FAILURE",
                error_message="timeout",
                retriable=True,
                payload_json=payload.model_dump(mode="json"),
            )
        )
        db.commit()

    def override_db():
        with Session() as db:
            yield db

    subject = CurrentSubject(
        identity_user_id="operator-1",
        tenant_id="tenant-routes",
        membership_id="membership-1",
        session_id="session-1",
        client_id="admin-web",
        client_type="web",
        subject_scope="tenant",
        roles=[],
        permissions=["quantity:read", "quantity:write", "quantity:export", "quantity:ingest"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = lambda: subject
    try:
        client = TestClient(app)
        listing = client.get("/api/v1/supply/quantities")
        assert listing.status_code == 200
        list_item = listing.json()["items"][0]
        sheet_id = list_item["id"]
        assert list_item["latest_model_source_version"] == "v1"
        assert list_item["latest_operation_status"] == "draft"
        assert list_item["part_count"] == 1
        assert list_item["matched_part_count"] == 0
        assert list_item["unmatched_part_count"] == 1
        assert list_item["match_rate"] == 0
        assert "sync_failure_message" not in list_item
        assert list_item["last_synced_at"]
        assert list_item["updated_at"]
        assert "total_amount" not in listing.text

        detail = client.get(f"/api/v1/supply/quantities/{sheet_id}")
        assert detail.status_code == 200
        assert detail.json()["faces"][0]["code"] == "face-1"
        assert detail.json()["faces"][0]["component_name"] == "组件"
        assert detail.json()["parts"][0]["component_name"] == "组件"
        operation_id = detail.json()["operation_versions"][0]["id"]
        part_id = detail.json()["parts"][0]["id"]

        copied = client.post(
            f"/api/v1/supply/quantities/{sheet_id}/operation-versions",
            json={
                "model_version_id": detail.json()["model_versions"][0]["id"],
                "source_operation_version_id": operation_id,
            },
        )
        assert copied.status_code == 201
        updated = client.patch(
            f"/api/v1/supply/quantities/{sheet_id}/operation-versions/{copied.json()['id']}/parts/{part_id}",
            json={"quantity": 2, "notes": "调整数量"},
        )
        assert updated.status_code == 200
        assert updated.json()["component_name"] == "组件"
        original_detail = client.get(
            f"/api/v1/supply/quantities/{sheet_id}",
            params={"operation_version_id": operation_id},
        )
        copied_detail = client.get(
            f"/api/v1/supply/quantities/{sheet_id}",
            params={"operation_version_id": copied.json()["id"]},
        )
        assert original_detail.status_code == 200
        assert copied_detail.status_code == 200
        assert original_detail.json()["parts"][0]["quantity"] == "1.0000"
        assert copied_detail.json()["parts"][0]["quantity"] == "2.0000"

        comparison = client.get(
            f"/api/v1/supply/quantities/{sheet_id}/compare",
            params={
                "left_operation_version_id": operation_id,
                "right_operation_version_id": copied.json()["id"],
            },
        )
        assert comparison.status_code == 200
        assert comparison.json()["changed"]
        assert "unit_price" not in comparison.text

        exports = client.get(f"/api/v1/supply/quantities/{sheet_id}/exports")
        assert exports.status_code == 200
        assert exports.json()[0]["id"] == "export-route"
        failures = client.get(f"/api/v1/supply/quantities/{sheet_id}/sync-failures")
        assert failures.status_code == 200
        assert failures.json()[0]["id"] == "failure-route"

        sync_records = client.get("/api/v1/supply/quantities/sync-records")
        assert sync_records.status_code == 200
        assert sync_records.json()["total"] == 2
        assert {item["status"] for item in sync_records.json()["items"]} == {"success", "failed"}
        failed_record = next(
            item for item in sync_records.json()["items"] if item["status"] == "failed"
        )
        assert failed_record["component_count"] == 1
        success_record = next(
            item for item in sync_records.json()["items"] if item["status"] == "success"
        )
        assert success_record["component_count"] == 1
        assert success_record["model_version_no"] == "2026.08.05-01"
        assert success_record["update_content"] == "更新客厅墙面算量"
        assert success_record["payload"]["model"] == []
        assert success_record["payload"]["su_plugin_version"] == "wangjia-su/1.4.2"
        assert success_record["payload"]["design_id"] == "design-route-001"
        assert success_record["payload"]["design_name"] == "客厅方案 A"
        assert success_record["payload"]["file_size_kb"] == 2048
        assert success_record["payload"]["checksum"] == "sha256:route-model"
        assert success_record["payload"]["extras"] == {"scene": "living", "layers": "3"}

        filtered = client.get(
            "/api/v1/supply/quantities/sync-records",
            params={"keyword": "XM-ROUTE", "status": "success"},
        )
        assert filtered.status_code == 200
        assert filtered.json()["total"] == 1

        sync_detail = client.get(
            f"/api/v1/supply/quantities/sync-records/{success_record['id']}"
        )
        assert sync_detail.status_code == 200
        assert sync_detail.json()["payload"]["model"][0]["name"] == "组件"

        publish_url = (
            f"/api/v1/supply/quantities/{sheet_id}/operation-versions/{operation_id}/publish"
        )
        subject.permissions.remove("quantity:write")
        assert client.post(publish_url).status_code == 403
        subject.permissions.append("quantity:write")
        assert client.post(publish_url.replace(sheet_id, "other-sheet")).status_code == 404
        app.dependency_overrides[require_subject] = lambda: replace(
            subject, tenant_id="other-tenant"
        )
        assert client.post(publish_url).status_code in (403, 404)
        app.dependency_overrides[require_subject] = lambda: subject
        published = client.post(publish_url)
        assert published.status_code == 200
        assert published.json()["status"] == "published"
        assert client.post(publish_url).status_code == 400
        assert client.patch(
            f"/api/v1/supply/quantities/{sheet_id}/operation-versions/{operation_id}/parts/{part_id}",
            json={"quantity": 3},
        ).status_code == 400
        persisted = client.get(f"/api/v1/supply/quantities/{sheet_id}")
        assert next(
            item for item in persisted.json()["operation_versions"] if item["id"] == operation_id
        )["status"] == "published"

        retried = client.post(
            f"/api/v1/supply/quantities/{sheet_id}/sync-failures/failure-route/retry"
        )
        assert retried.status_code == 200

        # 即时导出下载：无价格权限时禁止含价导出；授价格权限后直接返回 Excel 二进制流
        forbidden_price_download = client.post(
            f"/api/v1/supply/quantities/{sheet_id}/exports/download",
            json={
                "operation_version_id": operation_id,
                "format": "excel",
                "template": "detailed",
                "include_prices": True,
            },
        )
        assert forbidden_price_download.status_code == 403

        subject.permissions.append("quantity:price:read")
        downloaded = client.post(
            f"/api/v1/supply/quantities/{sheet_id}/exports/download",
            json={
                "operation_version_id": operation_id,
                "format": "excel",
                "template": "detailed",
                "include_prices": True,
            },
        )
        assert downloaded.status_code == 200
        assert (
            downloaded.headers["content-type"]
            == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        assert "attachment;" in downloaded.headers["content-disposition"]
        assert downloaded.content[:2] == b"PK"
        subject.permissions.remove("quantity:price:read")
    finally:
        app.dependency_overrides.clear()
