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
                id=str(uuid4()), tenant_id="tenant-quantity", module_code="supply", enabled=True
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
                id=str(uuid4()), tenant_id="tenant-product", module_code="supply", enabled=True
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
            assert model.designer_account == "designer01"
            assert model.payload_json["model_version_no"] == "V1.0"
            assert model.payload_json["update_content"] == "新增橱柜产品关联"
            assert model.duration_ms is not None

        detail = TestClient(app).get(
            f"/api/v1/supply/quantities/sync-records/{model_version_id}"
        )
        assert detail.status_code == 200
        assert detail.json()["model_version_no"] == "V1.0"
        assert detail.json()["update_content"] == "新增橱柜产品关联"
        assert detail.json()["designer_account"] == "designer01"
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
                module_code="supply",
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
                id=str(uuid4()), tenant_id="tenant-failure", module_code="supply", enabled=True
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
                id=str(uuid4()), tenant_id="tenant-retry", module_code="supply", enabled=True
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
