"""Tests for the product import endpoints (p1-ext-01).

Covers:
- 预览接口解析 .xls / .xlsx:类目分组行、物料行、品牌清洗、是否标志位
- 确认导入:行级隔离、二级类目校验、品牌按名查找/创建、初始 SKU、描述合成
"""

import zipfile
from datetime import UTC, datetime, timedelta
from io import BytesIO

import openpyxl
import pytest
import xlwt
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.main import app
from tests.helpers.material import mark_products_listed

TENANT_ID = "test-tenant"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

IMPORT_HEADERS = [
    "本部品对应的集采档位",
    "本部分是否在集采套餐内",
    "集采时间",
    "是否拟调整",
    "调整后对单方成本有什么影响",
    "调整后对效果有什么影响",
    "调整后对集采有什么影响",
    "其它说明",
    "编号",
    "使用部位",
    "名称",
    "品牌/供应商",
    "型号（规格）及颜色",
    "样板",
    "是否交付标准",
    "是否集采",
    "备注",
]


def _make_subject() -> CurrentSubject:
    return CurrentSubject(
        identity_user_id="test-user-id",
        tenant_id=TENANT_ID,
        membership_id="test-membership-id",
        session_id="test-session-id",
        client_id="supply-web",
        client_type="web",
        subject_scope="tenant",
        roles=[],
        permissions=["material:read", "material:write"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )


@pytest.fixture
def client() -> TestClient:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    _AuditedBase.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as seed_session:
        from uuid import uuid4

        from app.domains.identity.models import (
            AppClient,
            Tenant,
            TenantModuleAccess,
        )

        seed_session.add(
            Tenant(id=TENANT_ID, code="test-tenant", name="Test Tenant", status="active")
        )
        seed_session.add(
            TenantModuleAccess(
                id="test-supply-module",
                tenant_id=TENANT_ID,
                module_code="material",
                enabled=True,
            )
        )
        seed_session.add(
            AppClient(
                id=str(uuid4()),
                client_id="supply-web",
                client_type="web",
                display_name="Supply Web",
                description="Supply chain web app",
                enabled=True,
            )
        )
        seed_session.commit()

    def override_db():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = _make_subject

    test_client = TestClient(app)
    test_client.session_factory = SessionLocal
    yield test_client
    app.dependency_overrides.clear()


def _list_all_drafts(client: TestClient) -> None:
    """导入产品默认是草稿；只关心下游检索的用例直接置为已上架。"""
    with client.session_factory() as session:
        mark_products_listed(session)
        session.commit()


def _sample_rows() -> list[list[str]]:
    """表头 + 分组行 + 物料行 + 说明尾行,对齐交付清单格式。"""
    return [
        ["保利佛山-湖光玖棠项目1#公区（标准层）-交标材料清单"],
        IMPORT_HEADERS,
        ["1.0"] + [""] * 7 + ["石材（ST）"] + [""] * 8,
        [""] * 8
        + [
            "ST.01", "电梯门套线", "石材", "参考品牌：云山石业",
            "LM705A 2400*1200mm", "", "是", "是", "",
        ],
        [""] * 8
        + ["ST.02", "电梯轿厢地面", "石材", "不作指定", "玻利维亚黑大理石", "", "", "否", "深色"],
        [""] * 8 + ["瓷砖（CT）"] + [""] * 8,
        [""] * 8
        + ["CT.01", "标准层地面", "浅色瓷砖", "蒙娜丽莎", "900*1800mm 哑光", "", "是", "是", ""],
        ["以上为暂定品牌仅供参考，建议不对客户输出。"] + [""] * 16,
    ]


def _build_xlsx() -> bytes:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "公区"
    for row in _sample_rows():
        sheet.append(row)
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _build_xls() -> bytes:
    workbook = xlwt.Workbook()
    sheet = workbook.add_sheet("公区")
    for row_index, row in enumerate(_sample_rows()):
        for col_index, value in enumerate(row):
            sheet.write(row_index, col_index, value)
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _create_leaf_category(client: TestClient, name: str = "石材") -> str:
    parent = client.post("/api/v1/supply/materials/categories", json={"name": f"{name} Root"})
    child = client.post(
        "/api/v1/supply/materials/categories",
        json={"name": name, "parent_id": parent.json()["id"]},
    )
    return child.json()["id"]


# ===================================================================
# Preview
# ===================================================================
class TestImportPreview:
    def test_preview_parses_xlsx(self, client: TestClient):
        response = client.post(
            "/api/v1/supply/materials/products/import/preview",
            files={"file": ("清单.xlsx", _build_xlsx(), XLSX_MIME)},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["sheet_name"] == "公区"
        assert data["total"] == 3
        assert data["skipped"] == [{"row_no": 8, "reason": "非物料行（缺少编号和名称）"}]

        first, second, third = data["rows"]
        assert first["row_no"] == 4
        assert first["source_code"] == "ST.01"
        assert first["section"] == "石材（ST）"
        assert first["name"] == "石材"
        assert first["usage"] == "电梯门套线"
        assert first["brand_name"] == "云山石业"
        assert first["spec"] == "LM705A 2400*1200mm"
        assert first["is_delivery_standard"] is True
        assert first["is_centralized"] is True
        assert first["error"] is None

        assert second["brand_name"] is None  # 不作指定 被清洗为空
        assert second["is_delivery_standard"] is None
        assert second["is_centralized"] is False
        assert second["remark"] == "深色"

        assert third["section"] == "瓷砖（CT）"

    def test_preview_parses_legacy_xls(self, client: TestClient):
        response = client.post(
            "/api/v1/supply/materials/products/import/preview",
            files={"file": ("清单.xls", _build_xls(), "application/vnd.ms-excel")},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 3
        assert data["rows"][0]["source_code"] == "ST.01"
        assert data["rows"][0]["section"] == "石材（ST）"

    def test_preview_flags_row_missing_name(self, client: TestClient):
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.append(IMPORT_HEADERS)
        sheet.append([""] * 8 + ["ST.01", "电梯门套线", "", "云山石业", "spec", "", "", "", ""])
        output = BytesIO()
        workbook.save(output)
        response = client.post(
            "/api/v1/supply/materials/products/import/preview",
            files={"file": ("清单.xlsx", output.getvalue(), XLSX_MIME)},
        )
        assert response.status_code == 200
        row = response.json()["rows"][0]
        assert row["error"] == "缺少名称"
        assert row["name"] is None

    def test_preview_rejects_non_excel(self, client: TestClient):
        response = client.post(
            "/api/v1/supply/materials/products/import/preview",
            files={"file": ("notes.txt", b"hello", "text/plain")},
        )
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "IMPORT_PARSE_FAILED"

    def test_preview_rejects_workbook_without_header(self, client: TestClient):
        workbook = openpyxl.Workbook()
        workbook.active.append(["nothing", "here"])
        output = BytesIO()
        workbook.save(output)
        response = client.post(
            "/api/v1/supply/materials/products/import/preview",
            files={"file": ("清单.xlsx", output.getvalue(), XLSX_MIME)},
        )
        assert response.status_code == 422


# ===================================================================
# Confirm import
# ===================================================================
class TestImportConfirm:
    def test_import_creates_products_with_sku_and_brand(self, client: TestClient):
        response = client.post(
            "/api/v1/supply/materials/products/import",
            json={
                "items": [
                    {
                        "row_no": 4,
                        "name": "石材",
                        "brand_name": "云山石业",
                        "spec": "LM705A 2400*1200mm",
                        "unit": "m2",
                        "usage": "电梯门套线",
                        "remark": "深色",
                        "is_delivery_standard": True,
                        "is_centralized": True,
                    },
                    {
                        "row_no": 7,
                        "name": "浅色瓷砖",
                        "unit": "piece",
                    },
                ]
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 2
        assert data["created"] == 2
        assert data["failed"] == 0
        assert all(result["status"] == "created" for result in data["results"])

        products = client.get("/api/v1/supply/materials/products").json()
        assert len(products) == 2
        first = next(product for product in products if product["name"] == "石材")
        # 导入的产品类目保持为空,后续在列表中批量维护
        assert first["category_id"] is None
        assert first["description"] == "使用部位:电梯门套线"
        # 交付标准/集采/备注为结构化字段
        assert first["is_delivery_standard"] is True
        assert first["is_centralized"] is True
        assert first["remark"] == "深色"
        second = next(product for product in products if product["name"] == "浅色瓷砖")
        assert second["category_id"] is None
        assert second["description"] is None
        assert second["is_delivery_standard"] is None
        assert second["is_centralized"] is None
        assert second["remark"] is None

        brands = client.get("/api/v1/supply/materials/brands").json()
        assert [brand["name"] for brand in brands] == ["云山石业"]
        assert first["brand_id"] == brands[0]["id"]

        skus = client.get(
            "/api/v1/supply/materials/skus",
            params={"product_id": first["id"]},
        ).json()
        assert len(skus) == 1
        assert skus[0]["spec"] == "LM705A 2400*1200mm"
        assert skus[0]["unit"] == "m2"

    def test_import_reuses_existing_brand(self, client: TestClient):
        client.post("/api/v1/supply/materials/brands", json={"name": "云山石业"})
        response = client.post(
            "/api/v1/supply/materials/products/import",
            json={
                "items": [
                    {
                        "row_no": 1,
                        "name": "石材",
                        "brand_name": "云山石业",
                        "unit": "piece",
                    }
                ]
            },
        )
        assert response.json()["created"] == 1
        brands = client.get("/api/v1/supply/materials/brands").json()
        assert len(brands) == 1

    def test_import_row_failures_are_isolated(self, client: TestClient):
        response = client.post(
            "/api/v1/supply/materials/products/import",
            json={
                "items": [
                    {"row_no": 4, "name": "石材", "unit": "piece"},
                    {"row_no": 5, "name": "", "unit": "piece"},
                    {"row_no": 6, "name": "x" * 129, "unit": "piece"},
                    {"row_no": 7, "name": "缺单位", "unit": ""},
                    {"row_no": 8, "name": "备注超长", "unit": "piece", "remark": "r" * 501},
                ]
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["created"] == 1
        assert data["failed"] == 4
        by_row = {result["row_no"]: result for result in data["results"]}
        assert by_row[4]["status"] == "created"
        assert by_row[5]["status"] == "failed"
        assert "名称" in by_row[5]["error"]
        assert by_row[6]["status"] == "failed"
        assert "128" in by_row[6]["error"]
        assert by_row[7]["status"] == "failed"
        assert "单位" in by_row[7]["error"]
        assert by_row[8]["status"] == "failed"
        assert "500" in by_row[8]["error"]

        products = client.get("/api/v1/supply/materials/products").json()
        assert len(products) == 1
        assert products[0]["name"] == "石材"
        assert products[0]["category_id"] is None

    def test_imported_products_appear_in_material_search(self, client: TestClient):
        """类目为空的产品仍应出现在物料搜索中,category_path 为空数组。"""
        client.post(
            "/api/v1/supply/materials/products/import",
            json={"items": [{"row_no": 1, "name": "石材", "unit": "m2"}]},
        )
        _list_all_drafts(client)
        response = client.get("/api/v1/supply/materials")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        item = data["items"][0]
        assert item["name"] == "石材"
        assert item["category_path"] == []

    def test_imported_product_detail_without_category(self, client: TestClient):
        """空类目产品的 SKU 详情正常返回,category_path 为空数组。"""
        resp = client.post(
            "/api/v1/supply/materials/products/import",
            json={"items": [{"row_no": 1, "name": "石材", "unit": "m2"}]},
        )
        product_id = resp.json()["results"][0]["product_id"]
        _list_all_drafts(client)
        skus = client.get(
            "/api/v1/supply/materials/skus",
            params={"product_id": product_id},
        ).json()
        detail = client.get(f"/api/v1/supply/materials/{skus[0]['id']}")
        assert detail.status_code == 200
        assert detail.json()["category_path"] == []

    def test_import_invalid_fields_fail_per_row(self, client: TestClient):
        """超长字段记为该行失败,而不是让整单 422。"""
        response = client.post(
            "/api/v1/supply/materials/products/import",
            json={
                "items": [
                    {"row_no": 4, "name": "石材", "unit": "piece"},
                    {"row_no": 5, "name": "超长" * 100, "unit": "piece"},
                    {
                        "row_no": 6,
                        "name": "品牌超长",
                        "unit": "piece",
                        "brand_name": "b" * 129,
                    },
                ]
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["created"] == 1
        assert data["failed"] == 2
        by_row = {result["row_no"]: result for result in data["results"]}
        assert by_row[5]["status"] == "failed"
        assert "128" in by_row[5]["error"]
        assert by_row[6]["status"] == "failed"
        assert "品牌" in by_row[6]["error"]


# ===================================================================
# Batch category maintenance
# ===================================================================
class TestBatchCategory:
    def test_batch_update_assigns_category_to_imported_products(
        self, client: TestClient
    ):
        leaf_id = _create_leaf_category(client)
        resp = client.post(
            "/api/v1/supply/materials/products/import",
            json={
                "items": [
                    {"row_no": 1, "name": "石材", "unit": "piece"},
                    {"row_no": 2, "name": "瓷砖", "unit": "m2"},
                ]
            },
        )
        product_ids = [r["product_id"] for r in resp.json()["results"]]
        response = client.post(
            "/api/v1/supply/materials/products/batch-category",
            json={"product_ids": product_ids, "category_id": leaf_id},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 2
        assert data["updated"] == 2
        assert data["failed"] == 0
        assert all(r["status"] == "updated" for r in data["results"])

        products = client.get("/api/v1/supply/materials/products").json()
        assert all(product["category_id"] == leaf_id for product in products)

    def test_batch_update_rejects_top_level_category(self, client: TestClient):
        top_level = client.post(
            "/api/v1/supply/materials/categories", json={"name": "Top Only"}
        ).json()["id"]
        response = client.post(
            "/api/v1/supply/materials/products/batch-category",
            json={"product_ids": ["any"], "category_id": top_level},
        )
        assert response.status_code == 422

    def test_batch_update_unknown_category_returns_404(self, client: TestClient):
        response = client.post(
            "/api/v1/supply/materials/products/batch-category",
            json={"product_ids": ["any"], "category_id": "missing-id"},
        )
        assert response.status_code == 404

    def test_batch_update_row_failures_are_isolated(self, client: TestClient):
        leaf_id = _create_leaf_category(client)
        resp = client.post(
            "/api/v1/supply/materials/products/import",
            json={"items": [{"row_no": 1, "name": "石材", "unit": "piece"}]},
        )
        good_id = resp.json()["results"][0]["product_id"]
        response = client.post(
            "/api/v1/supply/materials/products/batch-category",
            json={
                "product_ids": [good_id, "missing-product"],
                "category_id": leaf_id,
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["updated"] == 1
        assert data["failed"] == 1
        by_id = {r["product_id"]: r for r in data["results"]}
        assert by_id[good_id]["status"] == "updated"
        assert by_id["missing-product"]["status"] == "failed"
        assert "not found" in by_id["missing-product"]["error"].lower()


class TestProductImportTemplate:
    def test_download_template_endpoint(self, client: TestClient):
        response = client.get("/api/v1/supply/materials/products/import/template")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/zip"
        assert "attachment" in response.headers["content-disposition"]
        assert len(response.content) > 0

        from app.domains.material.product_import import parse_product_import

        parsed = parse_product_import("产品导入模版.zip", response.content)
        assert parsed["total"] >= 4
        assert len(parsed["rows"]) >= 4
        assert all(r["error"] is None for r in parsed["rows"])
        sections = {r["section"] for r in parsed["rows"]}
        assert "石材（ST）" in sections
        assert "洁具五金（JJ）" in sections
        # 验证模版中带有的示例图片解析结果
        rows_with_img = [r for r in parsed["rows"] if r.get("image_filename")]
        assert len(rows_with_img) >= 2

    def test_header_fuzzy_matching(self):
        from app.domains.material.product_import import parse_product_import

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["产品编号（系列）", "产品名称", "型号", "规格", "品牌"])
        ws.append(["CT-01", "瓷砖1", "CDT18205AS-M", "900x1800", "马可波罗"])
        buf = BytesIO()
        wb.save(buf)

        parsed = parse_product_import("test.xlsx", buf.getvalue())
        assert parsed["total"] == 1
        assert parsed["rows"][0]["source_code"] == "CT-01"
        assert parsed["rows"][0]["name"] == "瓷砖1"
        assert parsed["rows"][0]["model"] == "CDT18205AS-M"
        assert parsed["rows"][0]["brand_name"] == "马可波罗"


class TestProductZipImport:
    @staticmethod
    def _create_sample_png() -> bytes:
        img = Image.new("RGB", (64, 64), (100, 150, 200))
        buf = BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    def test_zip_import_preview_and_commit(self, client: TestClient):
        # 1. 构造测试 Excel
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["编号", "名称", "规格", "品牌", "使用部位", "产品图片"])
        ws.append(["P01", "精装木地板", "1200x200mm", "大自然", "卧室地面", "images/floor.png"])
        ws.append(["P02", "嵌入式筒灯", "开孔75mm", "雷士", "吊顶", ""])  # 无图片列，按编号匹配
        ws.append(["P03", "全铜花洒", "三出水", "摩恩", "淋浴区", ""])  # 按名称匹配
        excel_buf = BytesIO()
        wb.save(excel_buf)

        # 2. 构造测试图片
        img = Image.new("RGB", (50, 50), (220, 220, 220))
        img_buf = BytesIO()
        img.save(img_buf, format="PNG")
        png_data = img_buf.getvalue()

        # 3. 打包成 ZIP
        zip_buf = BytesIO()
        with zipfile.ZipFile(zip_buf, "w") as zf:
            zf.writestr("物料清单.xlsx", excel_buf.getvalue())
            zf.writestr("images/floor.png", png_data)
            zf.writestr("images/P02.png", png_data)
            zf.writestr("images/全铜花洒.png", png_data)

        # 4. 测试预览接口
        response = client.post(
            "/api/v1/supply/materials/products/import/preview",
            files={"file": ("import.zip", zip_buf.getvalue(), "application/zip")},
        )
        assert response.status_code == 200, response.text
        preview_data = response.json()
        assert preview_data["total"] == 3
        rows = preview_data["rows"]
        assert rows[0]["image_filename"] == "floor.png"
        assert rows[0]["temp_image_key"] is not None
        assert rows[0]["image_preview_url"] is not None
        assert rows[1]["image_filename"] == "P02.png"
        assert rows[1]["temp_image_key"] is not None
        assert rows[2]["image_filename"] == "全铜花洒.png"
        assert rows[2]["temp_image_key"] is not None

        # 5. 测试确认导入
        import_payload = {
            "items": [
                {
                    "row_no": r["row_no"],
                    "name": r["name"],
                    "model": r["model"],
                    "brand_name": r["brand_name"],
                    "spec": r["spec"],
                    "usage": r["usage"],
                    "unit": "件",
                    "temp_image_key": r["temp_image_key"],
                }
                for r in rows
            ]
        }
        res_import = client.post(
            "/api/v1/supply/materials/products/import",
            json=import_payload,
        )
        assert res_import.status_code == 200, res_import.text
        import_result = res_import.json()
        assert import_result["created"] == 3
        assert import_result["failed"] == 0

        # 6. 查询生成的材料详情，验证主图已成功提升并生成签名 URL
        for res_row in import_result["results"]:
            pid = res_row["product_id"]
            get_res = client.get(f"/api/v1/supply/materials/products/{pid}")
            assert get_res.status_code == 200
            prod_data = get_res.json()
            assert prod_data["image_url"] is not None
            assert f"materials/products/{pid}/images/" in prod_data["image_url"]
            assert prod_data["image_url"].endswith(".png") or ".png?" in prod_data["image_url"]

    def test_zip_slip_rejection(self, client: TestClient):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["编号", "名称"])
        ws.append(["P01", "测试物料"])
        excel_buf = BytesIO()
        wb.save(excel_buf)

        zip_buf = BytesIO()
        with zipfile.ZipFile(zip_buf, "w") as zf:
            zf.writestr("物料清单.xlsx", excel_buf.getvalue())
            zf.writestr("../../../etc/passwd.png", b"fake image")

        response = client.post(
            "/api/v1/supply/materials/products/import/preview",
            files={"file": ("slip.zip", zip_buf.getvalue(), "application/zip")},
        )
        assert response.status_code == 422
        assert "非法路径" in response.json()["detail"]["message"]

