from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import IdentityUser, Tenant, TenantModuleAccess
from app.domains.material.models import (
    MaterialBrand,
    MaterialCategory,
    MaterialProduct,
    MaterialProductTag,
    MaterialTag,
    MaterialTagGroup,
)
from app.domains.projects.models import Project, ProjectProduct
from app.domains.quantity.models import (
    QuantityComponent,
    QuantityFace,
    QuantityModelVersion,
    QuantityPart,
    QuantitySyncFailure,
)
from app.main import app


def test_su_plugin_can_ingest_quantity_v2_payload():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(Tenant(id="tenant-quantity", code="tenant-quantity", name="T", status="active"))
        db.add(
            TenantModuleAccess(
                id=str(uuid4()), tenant_id="tenant-quantity", module_code="project", enabled=True
            )
        )
        db.commit()

    def override_db():
        with Session() as db:
            yield db

    subject = CurrentSubject(
        identity_user_id="user-1",
        tenant_id="tenant-quantity",
        membership_id="m-1",
        session_id="s-1",
        client_id="su-plugin",
        client_type="plugin",
        subject_scope="tenant",
        roles=[],
        permissions=["quantity:ingest", "quantity:read"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = lambda: subject
    try:
        response = TestClient(app).post(
            "/api/v1/su/quantities",
            json={
                "protocol_version": 2,
                "idempotency_key": "api-idem-1",
                "project": {"code": "XM-API-1", "name": "样板房"},
                "model_key": "model-api",
                "source_version": "v1",
                "components": [],
            },
        )
        assert response.status_code == 200
        assert response.json()["model_version_id"]
    finally:
        app.dependency_overrides.clear()


def test_su_plugin_stores_project_product_and_default_material_tags():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(
            IdentityUser(
                id="user-product",
                email="designer@example.com",
                username="designer01",
                password_hash="test-hash",
                display_name="设计师一号",
                status="active",
            )
        )
        db.add(Tenant(id="tenant-product", code="tenant-product", name="T", status="active"))
        db.add(
            TenantModuleAccess(
                id=str(uuid4()), tenant_id="tenant-product", module_code="project", enabled=True
            )
        )
        db.add(
            MaterialCategory(
                id="category-product",
                tenant_id="tenant-product",
                code="category-product",
                name="定制柜体",
            )
        )
        db.add(
            MaterialBrand(
                id="brand-product",
                tenant_id="tenant-product",
                code="brand-product",
                name="木作优选",
            )
        )
        db.add(
            MaterialTagGroup(
                id="tag-group-product",
                tenant_id="tenant-product",
                code="tag-group-product",
                name="产品标签",
            )
        )
        db.add(
            MaterialTag(
                id="tag-product",
                tenant_id="tenant-product",
                group_id="tag-group-product",
                code="tag-product",
                name="定制",
            )
        )
        db.add(
            MaterialProduct(
                approval_status="approved",
                id="catalog-product",
                tenant_id="tenant-product",
                category_id="category-product",
                brand_id="brand-product",
                code="MAT-CABINET-001",
                name="橱柜",
                status="active",
            )
        )
        db.add(
            MaterialProductTag(
                id="product-tag-link",
                tenant_id="tenant-product",
                product_id="catalog-product",
                tag_id="tag-product",
            )
        )
        db.add(
            Project(
                id="project-product",
                tenant_id="tenant-product",
                code="XM-PRODUCT",
                name="项目产品关联测试",
            )
        )
        db.add(
            ProjectProduct(
                id="project-product-link",
                tenant_id="tenant-product",
                project_id="project-product",
                product_id="catalog-product",
                project_product_code="PP-001",
            )
        )
        db.commit()

    def override_db():
        with Session() as db:
            yield db

    subject = CurrentSubject(
        identity_user_id="user-product",
        tenant_id="tenant-product",
        membership_id="m-product",
        session_id="s-product",
        client_id="su-plugin",
        client_type="plugin",
        subject_scope="tenant",
        roles=[],
        permissions=["quantity:ingest", "quantity:read"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = lambda: subject
    try:
        response = TestClient(app).post(
            "/api/v1/su/quantities",
            json={
                "protocol_version": 2,
                "idempotency_key": "project-product-idem",
                "project": {"code": "XM-PRODUCT", "name": "项目产品关联测试"},
                "model_key": "model-product",
                "source_version": "v1",
                "model_version_no": "V1.0",
                "update_content": "新增橱柜产品关联",
                "components": [
                    {
                        "code": "component-cabinet",
                        "name": "橱柜",
                        "component_type": "component_instance",
                        "quantity_tag": "面积+个数",
                        "project_product_id": "project-product-link",
                        "faces": [
                            {"code": "face-cabinet", "area_m2": 2.5},
                        ],
                        "parts": [
                            {
                                "code": "part-cabinet",
                                "name": "地柜",
                                "quantity": 1,
                                "unit": "套",
                            },
                        ],
                    }
                ],
            },
        )
        assert response.status_code == 200
        model_version_id = response.json()["model_version_id"]

        with Session() as db:
            component = db.query(QuantityComponent).one()
            face = db.query(QuantityFace).one()
            part = db.query(QuantityPart).one()
            model = db.get(QuantityModelVersion, model_version_id)
            assert component.project_product_id == "project-product-link"
            assert component.quantity_tag == "面积+个数"
            assert face.material_tag == "未指定材质"
            assert part.material_tag == "地柜"
            assert model.payload_json["components"][0]["project_product_id"] == (
                "project-product-link"
            )
            assert model.payload_json["components"][0]["quantity_tag"] == "面积+个数"
            assert model.model_version_no == "V1.0"
            assert model.update_content == "新增橱柜产品关联"
            assert model.designer_account == "设计师一号"
            assert model.payload_json["model_version_no"] == "V1.0"
            assert model.payload_json["update_content"] == "新增橱柜产品关联"
            assert model.duration_ms is not None

        detail = TestClient(app).get(
            f"/api/v1/supply/quantities/sync-records/{model_version_id}"
        )
        assert detail.status_code == 200
        assert detail.json()["model_version_no"] == "V1.0"
        assert detail.json()["update_content"] == "新增橱柜产品关联"
        assert detail.json()["designer_account"] == "设计师一号"
        assert detail.json()["duration_ms"] is not None
        assert detail.json()["raw_payload"]["components"][0]["code"] == (
            "component-cabinet"
        )
        mapped_component = detail.json()["payload"]["model"][0]
        assert mapped_component["quantity_tag"] == "面积+个数"
        assert mapped_component["project_product_code"] == "PP-001"
        assert mapped_component["catalog_code"] == "MAT-CABINET-001"
        assert mapped_component["product_name"] == "橱柜"
        assert mapped_component["brand_name"] == "木作优选"
        assert mapped_component["tag_names"] == ["定制"]
    finally:
        app.dependency_overrides.clear()


def test_invalid_project_product_returns_contract_error():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(
            Tenant(
                id="tenant-invalid-product",
                code="tenant-invalid-product",
                name="T",
                status="active",
            )
        )
        db.add(
            TenantModuleAccess(
                id=str(uuid4()),
                tenant_id="tenant-invalid-product",
                module_code="project",
                enabled=True,
            )
        )
        db.add(
            Project(
                id="project-invalid-product",
                tenant_id="tenant-invalid-product",
                code="XM-INVALID-PRODUCT",
                name="项目产品校验测试",
            )
        )
        db.add(
            Project(
                id="project-other",
                tenant_id="tenant-invalid-product",
                code="XM-OTHER",
                name="其他项目",
            )
        )
        db.add(
            Project(
                id="project-other-tenant",
                tenant_id="tenant-other",
                code="XM-INVALID-PRODUCT",
                name="其他租户项目",
            )
        )
        for category_id, product_id, product_status, tenant_id in (
            (
                "category-other-project",
                "product-other-project",
                "active",
                "tenant-invalid-product",
            ),
            (
                "category-deleted",
                "product-deleted",
                "active",
                "tenant-invalid-product",
            ),
            (
                "category-discontinued",
                "product-discontinued",
                "discontinued",
                "tenant-invalid-product",
            ),
            (
                "category-other-tenant",
                "product-other-tenant",
                "active",
                "tenant-other",
            ),
        ):
            db.add(
                MaterialCategory(
                    id=category_id,
                    tenant_id=tenant_id,
                    code=category_id,
                    name=category_id,
                )
            )
            db.add(
                MaterialProduct(
                    approval_status="approved",
                    id=product_id,
                    tenant_id=tenant_id,
                    category_id=category_id,
                    code=product_id,
                    name=product_id,
                    status=product_status,
                )
            )
        db.add_all(
            [
                ProjectProduct(
                    id="link-other-project",
                    tenant_id="tenant-invalid-product",
                    project_id="project-other",
                    product_id="product-other-project",
                ),
                ProjectProduct(
                    id="link-deleted",
                    tenant_id="tenant-invalid-product",
                    project_id="project-invalid-product",
                    product_id="product-deleted",
                    deleted_at=datetime.now(UTC),
                ),
                ProjectProduct(
                    id="link-discontinued",
                    tenant_id="tenant-invalid-product",
                    project_id="project-invalid-product",
                    product_id="product-discontinued",
                ),
                ProjectProduct(
                    id="link-other-tenant",
                    tenant_id="tenant-other",
                    project_id="project-other-tenant",
                    product_id="product-other-tenant",
                ),
            ]
        )
        db.commit()

    def override_db():
        with Session() as db:
            yield db

    subject = CurrentSubject(
        identity_user_id="user-invalid-product",
        tenant_id="tenant-invalid-product",
        membership_id="m-invalid-product",
        session_id="s-invalid-product",
        client_id="su-plugin",
        client_type="plugin",
        subject_scope="tenant",
        roles=[],
        permissions=["quantity:ingest"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = lambda: subject
    try:
        client = TestClient(app)
        for index, project_product_id in enumerate(
            (
                "missing",
                "link-other-project",
                "link-deleted",
                "link-discontinued",
                "link-other-tenant",
            )
        ):
            response = client.post(
                "/api/v1/su/quantities",
                json={
                    "protocol_version": 2,
                    "idempotency_key": f"invalid-project-product-{index}",
                    "project": {"code": "XM-INVALID-PRODUCT", "name": "项目产品校验测试"},
                    "model_key": f"model-invalid-{index}",
                    "source_version": "v1",
                    "components": [
                        {
                            "code": f"component-invalid-{index}",
                            "name": "组件",
                            "component_type": "component_instance",
                            "project_product_id": project_product_id,
                        }
                    ],
                },
            )
            assert response.status_code == 422
            assert response.json()["detail"]["code"] == "INVALID_PROJECT_PRODUCT"
    finally:
        app.dependency_overrides.clear()


def test_invalid_protocol_is_recorded_for_retry():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(Tenant(id="tenant-failure", code="tenant-failure", name="T", status="active"))
        db.add(
            TenantModuleAccess(
                id=str(uuid4()), tenant_id="tenant-failure", module_code="project", enabled=True
            )
        )
        db.commit()

    def override_db():
        with Session() as db:
            yield db

    subject = CurrentSubject(
        identity_user_id="u",
        tenant_id="tenant-failure",
        membership_id="m",
        session_id="s",
        client_id="su-plugin",
        client_type="plugin",
        subject_scope="tenant",
        roles=[],
        permissions=["quantity:ingest"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = lambda: subject
    try:
        response = TestClient(app).post(
            "/api/v1/su/quantities",
            json={
                "protocol_version": 1,
                "idempotency_key": "bad",
                "project": {"code": "XM-BAD", "name": "N"},
                "model_key": "m",
                "source_version": "v",
                "components": [],
            },
        )
        assert response.status_code == 422
        with Session() as db:
            failure = db.query(QuantitySyncFailure).filter_by(project_code="XM-BAD").one()
            assert failure.duration_ms is not None
            assert failure.designer_account == "u"
            assert failure.payload_json["protocol_version"] == 1
    finally:
        app.dependency_overrides.clear()


def test_retriable_failure_can_be_replayed():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(Tenant(id="tenant-retry", code="tenant-retry", name="T", status="active"))
        db.add(
            TenantModuleAccess(
                id=str(uuid4()), tenant_id="tenant-retry", module_code="project", enabled=True
            )
        )
        failure = QuantitySyncFailure(
            id="retry-failure",
            tenant_id="tenant-retry",
            project_code="XM-R",
            error_code="TRANSIENT_SYNC_FAILURE",
            error_message="timeout",
            retriable=True,
            payload_json={
                "protocol_version": 2,
                "idempotency_key": "retry-idem",
                "project": {"code": "XM-R", "name": "N"},
                "model_key": "m",
                "source_version": "v",
                "components": [],
            },
        )
        db.add(failure)
        db.commit()

    def override_db():
        with Session() as db:
            yield db

    subject = CurrentSubject(
        identity_user_id="u",
        tenant_id="tenant-retry",
        membership_id="m",
        session_id="s",
        client_id="su-plugin",
        client_type="plugin",
        subject_scope="tenant",
        roles=[],
        permissions=["quantity:ingest"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = lambda: subject
    try:
        response = TestClient(app).post("/api/v1/su/quantities/failures/retry-failure/retry")
        assert response.status_code == 200
        with Session() as db:
            assert db.get(QuantitySyncFailure, "retry-failure").retriable is False
    finally:
        app.dependency_overrides.clear()


def test_su_value_error_failure_uses_uuid_and_allows_repeated_failures():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(Tenant(id="tenant-val", code="tenant-val", name="T", status="active"))
        db.add(
            TenantModuleAccess(
                id=str(uuid4()), tenant_id="tenant-val", module_code="project", enabled=True
            )
        )
        db.commit()

    def override_db():
        with Session() as db:
            yield db

    subject = CurrentSubject(
        identity_user_id="u",
        tenant_id="tenant-val",
        membership_id="m",
        session_id="s",
        client_id="su-plugin",
        client_type="plugin",
        subject_scope="tenant",
        roles=[],
        permissions=["quantity:ingest"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = lambda: subject
    long_idem = "very-long-idempotency-key-" + ("x" * 40)
    bad_payload = {
        "protocol_version": 99,
        "idempotency_key": long_idem,
        "project": {"code": "XM-BAD-1", "name": "异常项目"},
        "model_key": "m",
        "source_version": "v1",
        "components": [],
    }
    try:
        client = TestClient(app)
        r1 = client.post("/api/v1/su/quantities", json=bad_payload)
        r2 = client.post("/api/v1/su/quantities", json=bad_payload)
        assert r1.status_code == 422
        assert r2.status_code == 422
        with Session() as db:
            failures = db.query(QuantitySyncFailure).all()
            assert len(failures) == 2
            assert all(f.id != long_idem and len(f.id) == 36 for f in failures)
    finally:
        app.dependency_overrides.clear()


def test_project_rename_syncs_sheet_name_and_list_queries_avoid_n_plus_1():
    from sqlalchemy import event

    from app.domains.quantity.service import QuantityService

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    tenant_id = "tenant-perf"
    with Session() as db:
        db.add(Tenant(id=tenant_id, code=tenant_id, name="T", status="active"))
        db.add(
            TenantModuleAccess(
                id=str(uuid4()), tenant_id=tenant_id, module_code="project", enabled=True
            )
        )
        for index in range(6):
            db.add(
                Project(
                    id=f"proj-{index}",
                    tenant_id=tenant_id,
                    code=f"XM-PERF-{index}",
                    name=f"原项目名-{index}",
                )
            )
        db.commit()

    def override_db():
        with Session() as db:
            yield db

    admin_su = CurrentSubject(
        identity_user_id="admin-u",
        tenant_id=tenant_id,
        membership_id="m",
        session_id="s",
        client_id="su-plugin",
        client_type="plugin",
        subject_scope="tenant",
        roles=["tenant-admin"],
        permissions=["quantity:ingest", "quantity:read", "project:write", "project:read"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = lambda: admin_su
    try:
        client = TestClient(app)
        for index in range(6):
            resp = client.post(
                "/api/v1/su/quantities",
                json={
                    "protocol_version": 2,
                    "idempotency_key": f"perf-idem-{index}",
                    "project": {"code": f"XM-PERF-{index}", "name": f"SU旧名-{index}"},
                    "model_key": f"model-{index}",
                    "source_version": "v1",
                    "components": [
                        {
                            "code": f"C-{index}",
                            "name": "地面",
                            "component_type": "surface",
                            "faces": [
                                {
                                    "code": f"F-{index}",
                                    "material_tag": "木地板",
                                    "area_m2": "10",
                                }
                            ],
                            "parts": [
                                {
                                    "code": f"P-{index}",
                                    "name": "木地板",
                                    "quantity": "10",
                                    "unit": "㎡",
                                }
                            ],
                        }
                    ],
                },
            )
            assert resp.status_code == 200

        # 更新项目 0 的名称，算量单名称应自动同步
        renamed = client.patch(
            "/api/v1/supply/projects/proj-0",
            json={"name": "改名后的项目0"},
        )
        assert renamed.status_code == 200

        with Session() as db:
            statements: list[str] = []

            def record(_conn, _cursor, statement, _params, _ctx, _many):
                statements.append(statement)

            event.listen(engine, "before_cursor_execute", record)
            try:
                svc = QuantityService(db)
                summaries = svc.list_sheet_summaries(tenant_id, can_read_price=True)
                sheet_sql_count = len(statements)
                statements.clear()
                records = svc.list_sync_records(tenant_id)
                sync_sql_count = len(statements)
            finally:
                event.remove(engine, "before_cursor_execute", record)

        assert len(summaries) == 6
        sheet0 = next(item for item in summaries if item["project_code"] == "XM-PERF-0")
        assert sheet0["name"] == "改名后的项目0"
        assert sheet0["part_count"] == 1
        assert len(records) == 6
        assert all(item["component_count"] == 1 and item["part_count"] == 1 for item in records)
        # 无论 6 张还是更多算量单，查询次数应为常数级（无 N+1）
        assert sheet_sql_count <= 8
        assert sync_sql_count <= 6
    finally:
        app.dependency_overrides.clear()


def test_duplicate_su_push_returns_deduplicated_flag_and_updates_sync_metadata():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(Tenant(id="tenant-dedup", code="tenant-dedup", name="T", status="active"))
        db.add(
            TenantModuleAccess(
                id=str(uuid4()), tenant_id="tenant-dedup", module_code="project", enabled=True
            )
        )
        db.commit()

    def override_db():
        with Session() as db:
            yield db

    subject = CurrentSubject(
        identity_user_id="user-dedup",
        tenant_id="tenant-dedup",
        membership_id="m-dedup",
        session_id="s-dedup",
        client_id="su-plugin",
        client_type="plugin",
        subject_scope="tenant",
        roles=[],
        permissions=["quantity:ingest", "quantity:read", "quantity:sync:read"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = lambda: subject
    try:
        client = TestClient(app)
        base_payload = {
            "protocol_version": 2,
            "idempotency_key": "idem-meta-update-1",
            "project": {"code": "XM-DEDUP", "name": "去重测试项目"},
            "model_key": "model-dedup",
            "source_version": "v1",
            "su_plugin_version": "wangjia-su/1.0.0",
            "file_size_kb": 1024,
            "components": [],
        }
        first = client.post("/api/v1/su/quantities", json=base_payload)
        assert first.status_code == 200
        assert first.json()["deduplicated"] is False

        second = client.post(
            "/api/v1/su/quantities",
            json={
                **base_payload,
                "su_plugin_version": "wangjia-su/1.5.0",
                "file_size_kb": 2048,
            },
        )
        assert second.status_code == 200
        assert second.json()["deduplicated"] is True
        assert second.json()["model_version_id"] == first.json()["model_version_id"]

        records = client.get("/api/v1/supply/quantities/sync-records")
        assert records.status_code == 200
        items = records.json()["items"]
        assert len(items) == 1
        assert items[0]["payload"]["su_plugin_version"] == "wangjia-su/1.5.0"
        assert items[0]["payload"]["file_size_kb"] == 2048
    finally:
        app.dependency_overrides.clear()
