"""Render secure quantity exports."""

from decimal import Decimal
from io import BytesIO
from pathlib import Path

import openpyxl
from openpyxl.styles import Font


def render_excel(
    template: str, include_prices: bool, project_info: dict, rows: list[dict]
) -> bytes:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = ("算量明细-" + project_info.get("code", ""))[:31]
    sheet.append(["项目编号", project_info.get("code", "")])
    sheet.append(["项目名称", project_info.get("name", "")])
    sheet.append([])
    headers = ["组件", "部品", "材料标签", "数量", "单位", "物料"]
    if template == "simple":
        headers = ["部品", "材料标签", "数量", "单位", "物料"]
    if include_prices:
        headers.extend(["单价", "小计"])
    sheet.append(headers)
    for cell in sheet[sheet.max_row]:
        cell.font = Font(bold=True)
    for item in rows:
        values = (
            [item.get("component"), item.get("part"), item.get("material_tag")]
            if template != "simple"
            else [item.get("part"), item.get("material_tag")]
        )
        values.extend([_number(item.get("quantity")), item.get("unit"), item.get("sku_name")])
        if include_prices:
            values.extend([_number(item.get("unit_price")), _number(item.get("subtotal"))])
        sheet.append(values)
    if include_prices:
        total = sum((Decimal(item.get("subtotal") or 0) for item in rows), Decimal(0))
        sheet.append(["合计"] + [None] * (len(headers) - 2) + [_number(total)])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def render_pdf(
    template: str, include_prices: bool, project_info: dict, rows: list[dict]
) -> bytes:
    import weasyprint
    from jinja2 import Environment, FileSystemLoader

    directory = Path(__file__).parent / "templates"
    environment = Environment(loader=FileSystemLoader(str(directory)))
    html = environment.get_template(f"quantity_{template}.html").render(
        include_prices=include_prices,
        project_info=project_info,
        rows=rows,
        total=sum((Decimal(item.get("subtotal") or 0) for item in rows), Decimal(0)),
    )
    return weasyprint.HTML(string=html).write_pdf()


def _number(value):
    return float(value) if value is not None else None
