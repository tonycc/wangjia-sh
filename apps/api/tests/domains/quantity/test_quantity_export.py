from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace

import openpyxl

from app.domains.quantity.export import render_excel, render_pdf


def test_price_free_excel_has_components_parts_and_no_price_columns():
    content = render_excel(
        template="detailed",
        include_prices=False,
        project_info={"code": "XM-EXPORT", "name": "导出项目"},
        rows=[
            {
                "component": "橱柜",
                "part": "地柜",
                "material_tag": "wood",
                "quantity": Decimal("2"),
                "unit": "套",
                "sku_name": "胡桃木地柜",
                "unit_price": Decimal("99.00"),
                "subtotal": Decimal("198.00"),
            }
        ],
    )
    workbook = openpyxl.load_workbook(BytesIO(content))
    values = [str(cell.value) for row in workbook.active.iter_rows() for cell in row if cell.value]
    assert "组件" in values
    assert "部品" in values
    assert "物料" in values
    assert "单价" not in values
    assert "小计" not in values
    assert "合计" not in values


def test_priced_excel_includes_price_columns_and_total():
    content = render_excel(
        template="detailed",
        include_prices=True,
        project_info={"code": "XM-EXPORT", "name": "导出项目"},
        rows=[
            {
                "component": "橱柜",
                "part": "地柜",
                "material_tag": "wood",
                "quantity": Decimal("2"),
                "unit": "套",
                "sku_name": "胡桃木地柜",
                "unit_price": Decimal("99.00"),
                "subtotal": Decimal("198.00"),
            }
        ],
    )
    workbook = openpyxl.load_workbook(BytesIO(content))
    values = [str(cell.value) for row in workbook.active.iter_rows() for cell in row if cell.value]
    assert "单价" in values
    assert "小计" in values
    assert "合计" in values


def test_price_free_pdf_template_has_no_price_labels(monkeypatch):
    rendered = {}

    class Html:
        def __init__(self, string):
            rendered["html"] = string

        def write_pdf(self):
            return b"pdf"

    monkeypatch.setitem(__import__("sys").modules, "weasyprint", SimpleNamespace(HTML=Html))
    assert (
        render_pdf(
            template="detailed",
            include_prices=False,
            project_info={"code": "XM-PDF", "name": "PDF 项目"},
            rows=[],
        )
        == b"pdf"
    )
    assert "单价" not in rendered["html"]
    assert "合计" not in rendered["html"]
