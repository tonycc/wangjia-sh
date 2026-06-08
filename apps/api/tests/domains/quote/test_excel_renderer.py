"""Tests for Excel renderer: render_excel function."""

import pytest

from app.domains.quote.export import render_excel


@pytest.fixture
def sample_bom_data() -> list[dict]:
    return [
        {
            "scene": "客厅",
            "surface": "地面",
            "material_tag": "瓷砖-A1",
            "quantity": "35.2",
            "unit": "m2",
            "sku_code": "SKU-001",
            "sku_name": "800×800瓷砖",
            "brand": "马可波罗",
            "unit_price": "88.00",
            "subtotal": "3097.60",
            "notes": "",
        },
        {
            "scene": "客厅",
            "surface": "墙面",
            "material_tag": "乳胶漆-米白",
            "quantity": "78.5",
            "unit": "m2",
            "sku_code": None,
            "sku_name": None,
            "brand": None,
            "unit_price": None,
            "subtotal": None,
            "notes": "",
        },
        {
            "scene": "卧室",
            "surface": "地面",
            "material_tag": "木地板-B1",
            "quantity": "22.0",
            "unit": "m2",
            "sku_code": "SKU-002",
            "sku_name": "实木复合地板",
            "brand": "圣象",
            "unit_price": "156.00",
            "subtotal": "3432.00",
            "notes": "",
        },
    ]


@pytest.fixture
def sample_project_info() -> dict:
    return {
        "code": "PRJ-001",
        "name": "府系A栋",
        "client_name": "保利",
        "address": "上海",
        "total_amount": "6529.60",
    }


# ---------------------------------------------------------------------------
# Detailed template tests
# ---------------------------------------------------------------------------
class TestDetailedTemplate:
    def test_render_detailed_returns_bytes(self, sample_bom_data, sample_project_info):
        """Detailed template returns non-empty bytes."""
        result = render_excel(
            template="detailed", bom_data=sample_bom_data, project_info=sample_project_info
        )
        assert isinstance(result, bytes)
        assert len(result) > 100

    def test_detailed_sheet_name_contains_project_code(
        self, sample_bom_data, sample_project_info
    ):
        """Sheet name should contain the project code."""
        result = render_excel(
            template="detailed", bom_data=sample_bom_data, project_info=sample_project_info
        )
        # openpyxl can re-read the bytes
        from io import BytesIO

        import openpyxl

        wb = openpyxl.load_workbook(BytesIO(result))
        assert "PRJ-001" in wb.sheetnames[0]
        assert "报价明细" in wb.sheetnames[0]

    def test_detailed_has_all_header_columns(self, sample_bom_data, sample_project_info):
        """Detailed template includes all 11 header columns."""
        from io import BytesIO

        import openpyxl

        result = render_excel(
            template="detailed", bom_data=sample_bom_data, project_info=sample_project_info
        )
        wb = openpyxl.load_workbook(BytesIO(result))
        ws = wb.active

        # Headers in row 6
        headers = [ws.cell(row=6, column=c).value for c in range(1, 12)]
        assert "场景" in headers
        assert "部位" in headers
        assert "材料标签" in headers
        assert "SKU编码" in headers
        assert "备注" in headers

    def test_detailed_summary_row_has_total(self, sample_bom_data, sample_project_info):
        """Detailed template ends with a summary row containing 合计."""
        from io import BytesIO

        import openpyxl

        result = render_excel(
            template="detailed", bom_data=sample_bom_data, project_info=sample_project_info
        )
        wb = openpyxl.load_workbook(BytesIO(result))
        ws = wb.active

        # Find 合计 cell
        found = False
        for row in ws.iter_rows(min_col=1, max_col=1, values_only=True):
            if row[0] == "合计":
                found = True
                break
        assert found, "合计 summary row not found"

    def test_detailed_shows_unmapped_placeholder(
        self, sample_bom_data, sample_project_info
    ):
        """Items without SKU mapping show （未映射） placeholder."""
        from io import BytesIO

        import openpyxl

        result = render_excel(
            template="detailed", bom_data=sample_bom_data, project_info=sample_project_info
        )
        wb = openpyxl.load_workbook(BytesIO(result))
        ws = wb.active

        # Row 8 (data row 2, the乳胶漆 item) should have （未映射）
        # Data starts at row 7 (header row 6 + 1)
        row8_values = [ws.cell(row=8, column=c).value for c in range(1, 12)]
        assert "（未映射）" in row8_values


# ---------------------------------------------------------------------------
# Summary template tests
# ---------------------------------------------------------------------------
class TestSummaryTemplate:
    def test_render_summary_returns_bytes(self, sample_bom_data, sample_project_info):
        """Summary template returns non-empty bytes."""
        result = render_excel(
            template="summary", bom_data=sample_bom_data, project_info=sample_project_info
        )
        assert isinstance(result, bytes)
        assert len(result) > 100

    def test_summary_aggregates_by_material_tag(
        self, sample_bom_data, sample_project_info
    ):
        """Summary aggregates items with same material_tag."""
        from io import BytesIO

        import openpyxl

        # Add a duplicate material_tag to test aggregation
        extra_data = sample_bom_data + [
            {
                "scene": "厨房",
                "surface": "墙面",
                "material_tag": "瓷砖-A1",
                "quantity": "10.0",
                "unit": "m2",
                "sku_code": "SKU-001",
                "sku_name": "800×800瓷砖",
                "brand": "马可波罗",
                "unit_price": "88.00",
                "subtotal": "880.00",
                "notes": "",
            }
        ]

        result = render_excel(
            template="summary",
            bom_data=extra_data,
            project_info=sample_project_info,
        )
        wb = openpyxl.load_workbook(BytesIO(result))
        ws = wb.active

        # Find the row for 瓷砖-A1 - should have aggregated qty 45.2
        found = False
        for row in ws.iter_rows(values_only=True):
            if row[0] == "瓷砖-A1":
                # Column 3 is total quantity
                assert row[2] == pytest.approx(45.2, rel=0.01)
                found = True
                break
        assert found, "Aggregated 瓷砖-A1 row not found"

    def test_summary_has_project_info(self, sample_bom_data, sample_project_info):
        """Summary includes project code and name."""
        from io import BytesIO

        import openpyxl

        result = render_excel(
            template="summary", bom_data=sample_bom_data, project_info=sample_project_info
        )
        wb = openpyxl.load_workbook(BytesIO(result))
        ws = wb.active

        # Project info in first rows
        assert "PRJ-001" in str(ws.cell(row=1, column=2).value)


# ---------------------------------------------------------------------------
# Simple template tests
# ---------------------------------------------------------------------------
class TestSimpleTemplate:
    def test_render_simple_returns_bytes(self, sample_bom_data, sample_project_info):
        """Simple template returns non-empty bytes."""
        result = render_excel(
            template="simple", bom_data=sample_bom_data, project_info=sample_project_info
        )
        assert isinstance(result, bytes)
        assert len(result) > 100

    def test_simple_has_minimal_columns(self, sample_bom_data, sample_project_info):
        """Simple template has only 5 columns (no scene, no sku details)."""
        from io import BytesIO

        import openpyxl

        result = render_excel(
            template="simple", bom_data=sample_bom_data, project_info=sample_project_info
        )
        wb = openpyxl.load_workbook(BytesIO(result))
        ws = wb.active

        # Headers in row 4
        headers = [ws.cell(row=4, column=c).value for c in range(1, 6)]
        assert headers == ["材料标签", "数量", "单位", "单价", "小计"]

    def test_simple_has_project_info(self, sample_bom_data, sample_project_info):
        """Simple includes project name."""
        from io import BytesIO

        import openpyxl

        result = render_excel(
            template="simple", bom_data=sample_bom_data, project_info=sample_project_info
        )
        wb = openpyxl.load_workbook(BytesIO(result))
        ws = wb.active

        assert "府系A栋" in str(ws.cell(row=1, column=2).value)


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------
class TestEdgeCases:
    def test_empty_bom_data(self):
        """Empty bom data should still produce a valid workbook."""
        result = render_excel(
            template="detailed",
            bom_data=[],
            project_info={
                "code": "TST",
                "name": "",
                "client_name": "",
                "address": "",
                "total_amount": "",
            },
        )
        assert isinstance(result, bytes)
        assert len(result) > 50

    def test_unknown_template_defaults_to_simple(self, sample_bom_data, sample_project_info):
        """Unknown template falls back to simple rendering."""
        result = render_excel(
            template="unknown_xyz",
            bom_data=sample_bom_data,
            project_info=sample_project_info,
        )
        # Should not raise, returns bytes
        assert isinstance(result, bytes)
        assert len(result) > 50

    def test_decimal_values_handled(self):
        """Decimal and string numeric values are handled correctly."""
        from decimal import Decimal

        data = [
            {
                "scene": "测试",
                "surface": "地面",
                "material_tag": "材料A",
                "quantity": Decimal("12.5"),
                "unit": "m2",
                "sku_code": "SKU-99",
                "sku_name": "测试SKU",
                "brand": "测试品牌",
                "unit_price": Decimal("99.99"),
                "subtotal": Decimal("1249.875"),
                "notes": "",
            }
        ]
        info = {
            "code": "D01",
            "name": "Decimal测试",
            "client_name": "",
            "address": "",
            "total_amount": "1249.88",
        }

        result = render_excel(template="detailed", bom_data=data, project_info=info)
        assert isinstance(result, bytes)
        assert len(result) > 100

    def test_none_numeric_values(self):
        """None values for numeric fields are handled gracefully."""
        data = [
            {
                "scene": "",
                "surface": "",
                "material_tag": "",
                "quantity": None,
                "unit": "",
                "sku_code": None,
                "sku_name": None,
                "brand": None,
                "unit_price": None,
                "subtotal": None,
                "notes": None,
            }
        ]
        info = {"code": "", "name": "", "client_name": "", "address": "", "total_amount": ""}

        result = render_excel(template="detailed", bom_data=data, project_info=info)
        assert isinstance(result, bytes)
        assert len(result) > 50
