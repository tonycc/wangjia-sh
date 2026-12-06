"""端到端测试：产品上传模板价格/有效期列、供应商必填校验与过期产品全链路禁用。"""

import zipfile
from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import uuid4

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.brand_party.models import BrandParty
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import AppClient, IdentityUser, Role, Tenant, TenantModuleAccess
from app.domains.material.models import MaterialPriceList, MaterialProduct
from app.domains.material.validity import current_business_date
from app.domains.projects.models import Project
from app.domains.quantity.models import QuantityMaterialSnapshot
from app.domains.quantity.service import QuantityService
from app.main import app
from tests.helpers.material import mark_products_listed

TENANT_ID = "validity-tenant"
ADMIN_ID = "validity-admin"
ADMIN_PERMS = [
    "brand_party:manage",
    "material:read",
    "material:write",
    "material:product:manage",
    "material:category:manage",
    "material:brand:manage",
    "project:read",
    "project:write",
]
SUPPLIER_PERMS = ["material:read", "material:own:write"]


def _subject(
    *,
    user_id: str,
    permissions: list[str],
    client_id: str = "supply-web",
) -> CurrentSubject:
    return CurrentSubject(
        identity_user_id=user_id,
        tenant_id=TENANT_ID,
        membership_id="m-1",
        session_id="s-1",
        client_id=client_id,
        client_type="web",
        subject_scope="tenant",
        roles=[],
        permissions=permissions,
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with Session() as seed_db:
        seed_db.add(
            Tenant(
                id=TENANT_ID,
                code="VAL",
                name="测试租户",
                status="active",
            )
        )
        seed_db.add(
            Role(
                id="role-supplier",
                tenant_id=None,
                code="brand-party",
                scope="tenant",
                name="供应商",
                is_system=True,
            )
        )
        for module_code in ("supplier", "material", "project"):
            seed_db.add(
                TenantModuleAccess(
                    id=f"val-module-{module_code}",
                    tenant_id=TENANT_ID,
                    module_code=module_code,
                    enabled=True,
                )
            )
        for client_id, client_type in (("supply-web", "web"), ("su-plugin", "plugin")):
            seed_db.add(
                AppClient(
                    id=str(uuid4()),
                    client_id=client_id,
                    client_type=client_type,
                    display_name=client_id,
                    enabled=True,
                )
            )
        seed_db.commit()

    state_box = {"subject": _subject(user_id=ADMIN_ID, permissions=ADMIN_PERMS)}

    def override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    def override_subject():
        return state_box["subject"]

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = override_subject
    tc = TestClient(app)
    tc.state_box = state_box  # type: ignore[attr-defined]
    tc.session_factory = Session  # type: ignore[attr-defined]
    yield tc
    app.dependency_overrides.clear()
    engine.dispose()


def _create_supplier(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/supply/brand-parties",
        json={
            "name": "测试供应商",
            "contact_name": "张三",
            "contact_phone": "13800001111",
            "account_name": "供应商账号",
            "account": "supplier@example.com",
            "password": "Password123!",
        },
    )
    assert resp.status_code == 201, resp.text
    with client.session_factory() as db:
        user = db.scalar(
            select(IdentityUser).where(IdentityUser.email == "supplier@example.com")
        )
        assert user is not None
        party = db.scalar(
            select(BrandParty).where(BrandParty.tenant_id == TENANT_ID)
        )
        assert party is not None
        return user.id


def _build_xlsx(headers: list[str], rows: list[list]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(headers)
    for row in rows:
        ws.append(row)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_import_template_contains_price_and_date_validity_columns(client: TestClient):
    resp = client.get("/api/v1/supply/materials/products/import/template")
    assert resp.status_code == 200
    with zipfile.ZipFile(BytesIO(resp.content)) as zf:
        excel_bytes = zf.read("物料清单.xlsx")
        readme = zf.read("使用说明.txt").decode("utf-8")

    wb = openpyxl.load_workbook(BytesIO(excel_bytes))
    ws = wb.active
    headers = [cell.value for cell in ws[1]]
    assert "价格（元）" in headers
    assert "有效期" in headers
    assert "价格（元）" in readme
    assert "有效期" in readme
    # 校验包含日期与价格数据验证规则及公式/提示配置
    dvs = {dv.type: dv for dv in ws.data_validations.dataValidation}
    assert "date" in dvs
    assert "decimal" in dvs
    assert dvs["date"].formula1 == "DATE(2000,1,1)"
    assert dvs["date"].formula2 == "DATE(2099,12,31)"
    assert dvs["date"].showInputMessage is True
    assert dvs["date"].showErrorMessage is True
    assert dvs["decimal"].showInputMessage is True
    assert dvs["decimal"].showErrorMessage is True

    # 下载后的模板压缩包可直接上传预览且无错误
    preview = client.post(
        "/api/v1/supply/materials/products/import/preview",
        files={"file": ("产品导入模版.zip", resp.content, "application/zip")},
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["total"] == 4
    first_row = body["rows"][0]
    assert first_row["price"] == "380.00"
    assert first_row["valid_until"] is not None
    assert first_row["error"] is None


def test_supplier_import_and_create_require_price_and_valid_until(client: TestClient):
    supplier_user_id = _create_supplier(client)
    parent = client.post("/api/v1/supply/materials/categories", json={"name": "石材"})
    cat = client.post(
        "/api/v1/supply/materials/categories",
        json={"name": "大理石", "parent_id": parent.json()["id"]},
    )
    cat_id = cat.json()["id"]

    client.state_box["subject"] = _subject(user_id=supplier_user_id, permissions=SUPPLIER_PERMS)
    brand = client.post("/api/v1/supply/materials/brands", json={"name": "供应商自有品牌"})
    brand_id = brand.json()["id"]

    future = (current_business_date() + timedelta(days=30)).isoformat()
    past = (current_business_date() - timedelta(days=1)).isoformat()

    # 供应商手工新建：缺少价格 / 缺少有效期 / 过期日期 均返回 422
    no_price = client.post(
        "/api/v1/supply/materials/products",
        json={
            "name": "无价产品",
            "category_id": cat_id,
            "brand_id": brand_id,
            "valid_until": future,
            "initial_sku": {"unit": "piece"},
        },
    )
    assert no_price.status_code == 422
    assert no_price.json()["detail"]["code"] == "PRICE_REQUIRED"

    no_validity = client.post(
        "/api/v1/supply/materials/products",
        json={
            "name": "无期产品",
            "category_id": cat_id,
            "brand_id": brand_id,
            "price": "199.00",
            "initial_sku": {"unit": "piece"},
        },
    )
    assert no_validity.status_code == 422
    assert no_validity.json()["detail"]["code"] == "VALIDITY_REQUIRED"

    past_validity = client.post(
        "/api/v1/supply/materials/products",
        json={
            "name": "过期产品",
            "category_id": cat_id,
            "brand_id": brand_id,
            "price": "199.00",
            "valid_until": past,
            "initial_sku": {"unit": "piece"},
        },
    )
    assert past_validity.status_code == 422
    assert past_validity.json()["detail"]["code"] == "INVALID_VALIDITY"

    # 供应商 Excel 预览：缺价格和有效期的行会报错
    xlsx = _build_xlsx(
        ["编号", "名称", "品牌/供应商", "价格（元）", "有效期"],
        [
            ["S.01", "缺价格和有效期", "供应商自有品牌", "", ""],
            ["S.02", "过期日期行", "供应商自有品牌", "188.50", past],
            ["S.03", "合规产品", "供应商自有品牌", "288.50", future],
        ],
    )
    preview = client.post(
        "/api/v1/supply/materials/products/import/preview",
        files={
            "file": (
                "supplier.xlsx",
                xlsx,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert preview.status_code == 200, preview.text
    rows = preview.json()["rows"]
    assert "缺少价格" in rows[0]["error"]
    assert "缺少有效期" in rows[0]["error"]
    assert "有效期不能早于今天" in rows[1]["error"]
    assert rows[2]["error"] is None
    assert rows[2]["price"] == "288.50"
    assert rows[2]["valid_until"] == future

    # 供应商提交导入：行级隔离校验，仅合规行落库并写入初始价目表
    imported = client.post(
        "/api/v1/supply/materials/products/import",
        json={
            "items": [
                {
                    "row_no": 2,
                    "name": "缺价格和有效期",
                    "brand_name": "供应商自有品牌",
                    "unit": "piece",
                },
                {
                    "row_no": 3,
                    "name": "过期日期行",
                    "brand_name": "供应商自有品牌",
                    "unit": "piece",
                    "price": "188.50",
                    "valid_until": past,
                },
                {
                    "row_no": 4,
                    "name": "合规产品",
                    "brand_name": "供应商自有品牌",
                    "unit": "piece",
                    "price": "288.50",
                    "valid_until": future,
                },
            ]
        },
    )
    assert imported.status_code == 200, imported.text
    res = imported.json()
    assert res["created"] == 1
    assert res["failed"] == 2
    assert res["results"][0]["error"] == "缺少价格"
    assert res["results"][1]["error"] == "有效期不能早于今天"
    created_id = res["results"][2]["product_id"]

    detail = client.get(f"/api/v1/supply/materials/products/{created_id}")
    assert detail.status_code == 200
    assert detail.json()["price"] == "¥288.50"
    assert detail.json()["valid_until"] == future
    assert detail.json()["is_expired"] is False

    # 校验初始价目表的 effective_to 已与有效期对齐
    with client.session_factory() as db:
        price_list = db.scalar(
            select(MaterialPriceList).where(MaterialPriceList.tenant_id == TENANT_ID)
        )
        assert price_list is not None
        assert price_list.effective_to.isoformat() == future


def test_expired_products_cannot_be_used_across_projects_su_and_quantity(client: TestClient):
    parent = client.post("/api/v1/supply/materials/categories", json={"name": "五金"})
    cat = client.post(
        "/api/v1/supply/materials/categories",
        json={"name": "龙头", "parent_id": parent.json()["id"]},
    )
    cat_id = cat.json()["id"]

    today = current_business_date()
    today_iso = today.isoformat()
    yesterday = today - timedelta(days=1)
    future_iso = (today + timedelta(days=60)).isoformat()

    # 1. 创建当天到期产品（含当日，应仍有效）与另一个稍后改为昨天的产品
    valid_resp = client.post(
        "/api/v1/supply/materials/products",
        json={
            "name": "当天有效龙头",
            "category_id": cat_id,
            "price": "100.00",
            "valid_until": today_iso,
            "initial_sku": {"name": "当天有效SKU", "unit": "piece"},
        },
    )
    assert valid_resp.status_code == 201, valid_resp.text
    valid_product_id = valid_resp.json()["id"]
    assert valid_resp.json()["is_expired"] is False

    expired_resp = client.post(
        "/api/v1/supply/materials/products",
        json={
            "name": "将过期龙头",
            "category_id": cat_id,
            "price": "200.00",
            "valid_until": today_iso,
            "initial_sku": {"name": "过期SKU", "unit": "piece"},
        },
    )
    assert expired_resp.status_code == 201, expired_resp.text
    expired_product_id = expired_resp.json()["id"]
    expired_sku_id = client.get(
        "/api/v1/supply/materials/skus",
        params={"product_id": expired_product_id},
    ).json()[0]["id"]

    # 模拟时间推移使该产品过了有效期日期
    with client.session_factory() as db:
        # 本用例只关心下游过期拦截，直接把两个草稿产品置为已上架
        mark_products_listed(db, valid_product_id, expired_product_id)
        prod = db.get(MaterialProduct, expired_product_id)
        assert prod is not None
        prod.valid_until = yesterday
        project = Project(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="PRJ-EXP",
            name="测试项目",
        )
        db.add(project)
        db.commit()
        project_id = project.id

    # 2. 产品列表接口返回 is_expired=True，支持 status=expired 筛选
    all_products = {p["id"]: p for p in client.get("/api/v1/supply/materials/products").json()}
    assert all_products[expired_product_id]["is_expired"] is True
    assert all_products[valid_product_id]["is_expired"] is False

    expired_only = client.get(
        "/api/v1/supply/materials/products", params={"status": "expired"}
    ).json()
    assert [p["id"] for p in expired_only] == [expired_product_id]

    # 3. 项目产品库：可选列表排除过期产品，直接添加返回 422 PRODUCT_EXPIRED
    available = client.get(f"/api/v1/supply/projects/{project_id}/products/available").json()
    available_ids = [item["id"] for item in available]
    assert valid_product_id in available_ids
    assert expired_product_id not in available_ids

    add_expired = client.post(
        f"/api/v1/supply/projects/{project_id}/products",
        json={"product_id": expired_product_id, "project_product_code": "P-EXP"},
    )
    assert add_expired.status_code == 422
    assert add_expired.json()["detail"]["code"] == "PRODUCT_EXPIRED"

    # 4. SU 插件物料检索排除过期产品
    client.state_box["subject"] = _subject(
        user_id=ADMIN_ID, permissions=ADMIN_PERMS, client_id="su-plugin"
    )
    su_items = client.get("/api/v1/su/materials").json()["items"]
    su_product_ids = {item["product"]["id"] for item in su_items}
    assert valid_product_id in su_product_ids
    assert expired_product_id not in su_product_ids
    client.state_box["subject"] = _subject(user_id=ADMIN_ID, permissions=ADMIN_PERMS)

    # 5. 智能算量手工绑定 SKU 时拦截过期产品
    with client.session_factory() as db:
        q_service = QuantityService(db)
        snapshot = QuantityMaterialSnapshot(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            operation_version_id="op-1",
            part_id="part-1",
            quantity=1,
        )
        with pytest.raises(ValueError, match="已过有效期"):
            q_service._apply_sku_snapshot(snapshot, TENANT_ID, expired_sku_id)

    # 6. 通过编辑延长有效期（续期）后，恢复为有效并重新可被项目选用
    renew = client.patch(
        f"/api/v1/supply/materials/products/{expired_product_id}",
        json={"valid_until": future_iso},
    )
    assert renew.status_code == 200, renew.text
    assert renew.json()["is_expired"] is False
    assert renew.json()["price"] == "¥200.00"

    add_after_renew = client.post(
        f"/api/v1/supply/projects/{project_id}/products",
        json={"product_id": expired_product_id, "project_product_code": "P-RENEW"},
    )
    assert add_after_renew.status_code == 201, add_after_renew.text


def test_import_parses_excel_float_noise_serial_dates_and_header_variants():
    """验证 Excel 浮点尾数噪声、日期序列号及常见价格/有效期表头变体的解析与防冲突。"""
    import xlwt

    from app.domains.material.product_import import parse_product_import

    future = current_business_date() + timedelta(days=90)
    future_serial = (future - datetime(1899, 12, 30).date()).days

    # 1. .xls 浮点尾数噪声（如 100.1 + 200.2 = 300.29999999999995）可正确规整，真实三位小数仍拒绝
    wb_xls = xlwt.Workbook()
    ws_xls = wb_xls.add_sheet("物料")
    ws_xls.write(0, 0, "编号")
    ws_xls.write(0, 1, "名称")
    ws_xls.write(0, 2, "单价")
    ws_xls.write(0, 3, "有效期")
    ws_xls.write(1, 0, "X01")
    ws_xls.write(1, 1, "浮点噪声价格")
    ws_xls.write(1, 2, 100.1 + 200.2)
    ws_xls.write(1, 3, future_serial)
    ws_xls.write(2, 0, "X02")
    ws_xls.write(2, 1, "真实三位小数")
    ws_xls.write(2, 2, 123.456)
    ws_xls.write(2, 3, 99999)
    xls_buf = BytesIO()
    wb_xls.save(xls_buf)

    parsed_xls = parse_product_import("float_noise.xls", xls_buf.getvalue())
    row1, row2 = parsed_xls["rows"]
    assert row1["price"] == "300.30"
    assert row1["valid_until"] == future.isoformat()
    assert row1["error"] is None
    assert "最多保留两位小数" in row2["error"]
    assert "有效期格式无效" in row2["error"]

    # 2. 真实 Excel 保存的 .xlsx 中含 IEEE-754 尾数（如 <v>116.69999999999999</v>）及数字日期序列号
    xlsx_raw = _build_xlsx(
        ["编号", "名称", "集采价", "有效日期至"],
        [["P01", "大理石", 116.7, future_serial + 0.5]],
    )
    with zipfile.ZipFile(BytesIO(xlsx_raw)) as zin:
        xml_text = zin.read("xl/worksheets/sheet1.xml").decode("utf-8")
        xml_mod = xml_text.replace("<v>116.7</v>", "<v>116.69999999999999</v>")
        mod_buf = BytesIO()
        with zipfile.ZipFile(mod_buf, "w") as zout:
            for item in zin.infolist():
                data = (
                    xml_mod.encode("utf-8")
                    if item.filename == "xl/worksheets/sheet1.xml"
                    else zin.read(item.filename)
                )
                zout.writestr(item, data)

    parsed_xlsx = parse_product_import("excel_ieee754.xlsx", mod_buf.getvalue())
    assert parsed_xlsx["rows"][0]["price"] == "116.70"
    assert parsed_xlsx["rows"][0]["valid_until"] == future.isoformat()
    assert parsed_xlsx["rows"][0]["error"] is None

    # 3. 常见表头变体识别，且仅有「报价有效期」时不会被误识别为价格列
    variant_xlsx = _build_xlsx(
        ["编号", "名称", "参考价（元）", "到期日期"],
        [["V01", "灯具", 199.5, future.isoformat()]],
    )
    parsed_variant = parse_product_import("variant.xlsx", variant_xlsx)
    assert parsed_variant["rows"][0]["price"] == "199.50"
    assert parsed_variant["rows"][0]["valid_until"] == future.isoformat()

    quote_validity_only = _build_xlsx(
        ["编号", "名称", "报价有效期"],
        [["V02", "仅含报价有效期", future.isoformat()]],
    )
    parsed_qv = parse_product_import("qv.xlsx", quote_validity_only)
    assert parsed_qv["rows"][0]["price"] is None
    assert parsed_qv["rows"][0]["valid_until"] == future.isoformat()
    assert parsed_qv["rows"][0]["error"] is None


def test_update_product_supports_inline_price_upsert_and_supplier_guard(client: TestClient):
    """验证产品编辑接口支持补充、修改与清空初始价格，且供应商禁止清空价格。"""
    future = (current_business_date() + timedelta(days=60)).isoformat()

    # 1. 管理员导入一条无价草稿，随后通过 PATCH 补充价格、修改价格、清空价格
    imported = client.post(
        "/api/v1/supply/materials/products/import",
        json={
            "items": [
                {
                    "row_no": 2,
                    "name": "待补价草稿",
                    "unit": "piece",
                    "valid_until": future,
                }
            ]
        },
    )
    assert imported.status_code == 200
    product_id = imported.json()["results"][0]["product_id"]

    # 补充价格 -> 自动创建初始价目表并对齐有效期
    set_price = client.patch(
        f"/api/v1/supply/materials/products/{product_id}",
        json={"price": "388.50"},
    )
    assert set_price.status_code == 200, set_price.text
    assert set_price.json()["price"] == "¥388.50"
    with client.session_factory() as db:
        price_list = db.scalar(
            select(MaterialPriceList).where(
                MaterialPriceList.tenant_id == TENANT_ID,
                MaterialPriceList.deleted_at.is_(None),
            )
        )
        assert price_list is not None
        assert price_list.effective_to.isoformat() == future

    # 修改价格 -> 原初始价目表更新生效
    update_price = client.patch(
        f"/api/v1/supply/materials/products/{product_id}",
        json={"price": "420.00"},
    )
    assert update_price.status_code == 200, update_price.text
    assert update_price.json()["price"] == "¥420.00"

    # 管理员清空价格 -> 初始价目表软删，价格变为空
    clear_price = client.patch(
        f"/api/v1/supply/materials/products/{product_id}",
        json={"price": None},
    )
    assert clear_price.status_code == 200, clear_price.text
    assert clear_price.json()["price"] is None

    # 2. 供应商可以修改草稿价格，但禁止将价格清空为 null
    supplier_user_id = _create_supplier(client)
    client.state_box["subject"] = _subject(user_id=supplier_user_id, permissions=SUPPLIER_PERMS)
    client.post("/api/v1/supply/materials/brands", json={"name": "供应商调价品牌"})
    sup_imp = client.post(
        "/api/v1/supply/materials/products/import",
        json={
            "items": [
                {
                    "row_no": 2,
                    "name": "供应商草稿",
                    "brand_name": "供应商调价品牌",
                    "unit": "piece",
                    "price": "199.00",
                    "valid_until": future,
                }
            ]
        },
    )
    assert sup_imp.status_code == 200
    sup_product_id = sup_imp.json()["results"][0]["product_id"]

    sup_clear = client.patch(
        f"/api/v1/supply/materials/products/{sup_product_id}",
        json={"price": None},
    )
    assert sup_clear.status_code == 422
    assert sup_clear.json()["detail"]["code"] == "PRICE_REQUIRED"

    sup_update = client.patch(
        f"/api/v1/supply/materials/products/{sup_product_id}",
        json={"price": "259.90"},
    )
    assert sup_update.status_code == 200, sup_update.text
    assert sup_update.json()["price"] == "¥259.90"
