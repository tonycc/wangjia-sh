"""Excel and PDF renderers for quote exports."""

from decimal import Decimal
from io import BytesIO
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


def render_excel(template: str, bom_data: list[dict], project_info: dict) -> bytes:
    """Render quote to Excel bytes.

    Args:
        template: One of "detailed", "summary", "simple".
        bom_data: List of dicts with bom item fields.
        project_info: Dict with project metadata (code, name, client_name, etc.).

    Returns:
        Excel file as bytes.
    """
    wb = openpyxl.Workbook()

    if template == "detailed":
        _render_detailed_sheet(wb, bom_data, project_info)
    elif template == "summary":
        _render_summary_sheet(wb, bom_data, project_info)
    elif template == "simple":
        _render_simple_sheet(wb, bom_data, project_info)
    else:
        # Default to simple for unknown templates
        _render_simple_sheet(wb, bom_data, project_info)

    output = BytesIO()
    wb.save(output)
    return output.getvalue()


# ---------------------------------------------------------------------------
# Shared styles
# ---------------------------------------------------------------------------
HEADER_FILL = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
HEADER_FONT = Font(bold=True, size=11)
THIN_BORDER = Border(
    left=Side(style="thin"),
    right=Side(style="thin"),
    top=Side(style="thin"),
    bottom=Side(style="thin"),
)
TOTAL_FONT = Font(bold=True, size=11)


def _style_header(ws, headers: list[str]) -> None:
    """Apply header styling to the first row."""
    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = THIN_BORDER


def _auto_width(ws, col_count: int, min_width: int = 8, max_width: int = 30) -> None:
    """Auto-fit column widths based on content."""
    for col in range(1, col_count + 1):
        max_len = min_width
        col_letter = get_column_letter(col)
        for row in ws.iter_rows(min_col=col, max_col=col, values_only=False):
            for cell in row:
                if cell.value:
                    cell_len = len(str(cell.value))
                    if cell_len > max_len:
                        max_len = cell_len
        ws.column_dimensions[col_letter].width = min(max_len + 2, max_width)


# ---------------------------------------------------------------------------
# Detailed template
# ---------------------------------------------------------------------------
def _render_detailed_sheet(wb, bom_data: list[dict], project_info: dict) -> None:
    """Detailed template: all bom items grouped by scene."""
    ws = wb.active
    code = project_info.get("code", "")
    sheet_name = f"报价明细-{code}"[:31]
    ws.title = sheet_name

    headers = [
        "场景", "部位", "材料标签", "数量", "单位",
        "SKU编码", "SKU名称", "品牌", "单价", "小计", "备注",
    ]

    # Project info header rows
    ws.cell(row=1, column=1, value="项目编号:").font = Font(bold=True)
    ws.cell(row=1, column=2, value=project_info.get("code", ""))
    ws.cell(row=2, column=1, value="项目名称:").font = Font(bold=True)
    ws.cell(row=2, column=2, value=project_info.get("name", ""))
    ws.cell(row=3, column=1, value="客户名称:").font = Font(bold=True)
    ws.cell(row=3, column=2, value=project_info.get("client_name", ""))
    ws.cell(row=4, column=1, value="项目地址:").font = Font(bold=True)
    ws.cell(row=4, column=2, value=project_info.get("address", ""))

    header_row = 6
    _style_header_row(ws, header_row, headers)

    # Data rows
    total = 0.0
    for i, item in enumerate(bom_data):
        row = header_row + 1 + i
        ws.cell(row=row, column=1, value=item.get("scene", "")).border = THIN_BORDER
        ws.cell(row=row, column=2, value=item.get("surface", "")).border = THIN_BORDER
        ws.cell(row=row, column=3, value=item.get("material_tag", "")).border = THIN_BORDER
        _set_num_cell(ws, row, 4, item.get("quantity"))
        ws.cell(row=row, column=5, value=item.get("unit", "")).border = THIN_BORDER
        ws.cell(
            row=row, column=6, value=item.get("sku_code", "") or "（未映射）"
        ).border = THIN_BORDER
        ws.cell(
            row=row, column=7, value=item.get("sku_name", "") or "（未映射）"
        ).border = THIN_BORDER
        ws.cell(
            row=row, column=8, value=item.get("brand", "") or "（未映射）"
        ).border = THIN_BORDER
        _set_num_cell(ws, row, 9, item.get("unit_price"))
        subtotal = _set_num_cell(ws, row, 10, item.get("subtotal"))
        ws.cell(row=row, column=11, value=item.get("notes", "")).border = THIN_BORDER
        if subtotal is not None:
            total += subtotal

    # Summary row
    total_row = header_row + 1 + len(bom_data)
    ws.merge_cells(start_row=total_row, start_column=1, end_row=total_row, end_column=9)
    summary_cell = ws.cell(row=total_row, column=1, value="合计")
    summary_cell.font = TOTAL_FONT
    summary_cell.alignment = Alignment(horizontal="right")
    ws.cell(row=total_row, column=10, value=round(total, 2)).font = TOTAL_FONT
    ws.cell(row=total_row, column=10).number_format = "#,##0.00"
    for c in range(1, 12):
        ws.cell(row=total_row, column=c).border = THIN_BORDER

    _auto_width(ws, len(headers))


def _style_header_row(ws, row: int, headers: list[str]) -> None:
    """Apply header styling to a specific row."""
    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=row, column=col, value=header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = THIN_BORDER


# ---------------------------------------------------------------------------
# Summary template
# ---------------------------------------------------------------------------
def _render_summary_sheet(wb, bom_data: list[dict], project_info: dict) -> None:
    """Summary template: aggregate by material_tag with quantities."""
    ws = wb.active
    ws.title = f"报价汇总-{project_info.get('code', '')}"[:31]

    # Project info
    ws.cell(row=1, column=1, value="项目编号:").font = Font(bold=True)
    ws.cell(row=1, column=2, value=project_info.get("code", ""))
    ws.cell(row=2, column=1, value="项目名称:").font = Font(bold=True)
    ws.cell(row=2, column=2, value=project_info.get("name", ""))
    ws.cell(row=3, column=1, value="客户名称:").font = Font(bold=True)
    ws.cell(row=3, column=2, value=project_info.get("client_name", ""))

    headers = ["材料标签", "部位", "总数量", "单位", "SKU编码", "SKU名称", "品牌", "单价", "小计"]
    header_row = 5
    _style_header_row(ws, header_row, headers)

    # Aggregate by material_tag
    aggregated: dict[str, dict] = {}
    for item in bom_data:
        tag = item.get("material_tag", "")
        if tag not in aggregated:
            aggregated[tag] = {
                "material_tag": tag,
                "surface": item.get("surface", ""),
                "total_qty": 0.0,
                "unit": item.get("unit", ""),
                "sku_code": item.get("sku_code", ""),
                "sku_name": item.get("sku_name", ""),
                "brand": item.get("brand", ""),
                "unit_price": _to_num(item.get("unit_price")),
                "total_subtotal": 0.0,
            }
        qty = _to_num(item.get("quantity")) or 0
        aggregated[tag]["total_qty"] += qty
        sub = _to_num(item.get("subtotal")) or 0
        aggregated[tag]["total_subtotal"] += sub

    grand_total = 0.0
    for i, agg in enumerate(aggregated.values()):
        row = header_row + 1 + i
        ws.cell(row=row, column=1, value=agg["material_tag"]).border = THIN_BORDER
        ws.cell(row=row, column=2, value=agg["surface"]).border = THIN_BORDER
        _set_num_cell(ws, row, 3, agg["total_qty"])
        ws.cell(row=row, column=4, value=agg["unit"]).border = THIN_BORDER
        ws.cell(row=row, column=5, value=agg["sku_code"] or "（未映射）").border = THIN_BORDER
        ws.cell(row=row, column=6, value=agg["sku_name"] or "（未映射）").border = THIN_BORDER
        ws.cell(row=row, column=7, value=agg["brand"] or "（未映射）").border = THIN_BORDER
        _set_num_cell(ws, row, 8, agg["unit_price"])
        _set_num_cell(ws, row, 9, round(agg["total_subtotal"], 2))
        grand_total += agg["total_subtotal"]

    # Grand total row
    total_row = header_row + 1 + len(aggregated)
    ws.merge_cells(start_row=total_row, start_column=1, end_row=total_row, end_column=8)
    total_cell = ws.cell(row=total_row, column=1, value="合计")
    total_cell.font = TOTAL_FONT
    total_cell.alignment = Alignment(horizontal="right")
    ws.cell(row=total_row, column=9, value=round(grand_total, 2)).font = TOTAL_FONT
    ws.cell(row=total_row, column=9).number_format = "#,##0.00"
    for c in range(1, 10):
        ws.cell(row=total_row, column=c).border = THIN_BORDER

    _auto_width(ws, len(headers))


# ---------------------------------------------------------------------------
# Simple template
# ---------------------------------------------------------------------------
def _render_simple_sheet(wb, bom_data: list[dict], project_info: dict) -> None:
    """Simple template: minimal columns with material, qty, unit, price, subtotal."""
    ws = wb.active
    ws.title = "报价单"

    # Project info
    ws.cell(row=1, column=1, value="项目名称:").font = Font(bold=True)
    ws.cell(row=1, column=2, value=project_info.get("name", ""))
    ws.cell(row=2, column=1, value="客户:").font = Font(bold=True)
    ws.cell(row=2, column=2, value=project_info.get("client_name", ""))

    headers = ["材料标签", "数量", "单位", "单价", "小计"]
    header_row = 4
    _style_header_row(ws, header_row, headers)

    total = 0.0
    for i, item in enumerate(bom_data):
        row = header_row + 1 + i
        ws.cell(row=row, column=1, value=item.get("material_tag", "")).border = THIN_BORDER
        _set_num_cell(ws, row, 2, item.get("quantity"))
        ws.cell(row=row, column=3, value=item.get("unit", "")).border = THIN_BORDER
        _set_num_cell(ws, row, 4, item.get("unit_price"))
        sub = _set_num_cell(ws, row, 5, item.get("subtotal"))
        if sub is not None:
            total += sub

    total_row = header_row + 1 + len(bom_data)
    ws.merge_cells(start_row=total_row, start_column=1, end_row=total_row, end_column=4)
    total_cell = ws.cell(row=total_row, column=1, value="合计")
    total_cell.font = TOTAL_FONT
    total_cell.alignment = Alignment(horizontal="right")
    ws.cell(row=total_row, column=5, value=round(total, 2)).font = TOTAL_FONT
    ws.cell(row=total_row, column=5).number_format = "#,##0.00"
    for c in range(1, 6):
        ws.cell(row=total_row, column=c).border = THIN_BORDER

    _auto_width(ws, len(headers))


# ---------------------------------------------------------------------------
# PDF rendering
# ---------------------------------------------------------------------------
def render_pdf(template: str, bom_data: list[dict], project_info: dict) -> bytes:
    """Render quote to PDF bytes using Jinja2 + WeasyPrint.

    Args:
        template: One of "detailed", "summary", "simple".
        bom_data: List of dicts with bom item fields.
        project_info: Dict with project metadata.

    Returns:
        PDF file as bytes.
    """
    import weasyprint
    from jinja2 import Environment, FileSystemLoader

    template_dir = Path(__file__).parent / "templates"
    env = Environment(loader=FileSystemLoader(str(template_dir)))
    tmpl = env.get_template(f"quote_{template}.html")

    html = tmpl.render(bom_data=bom_data, project_info=project_info)
    return weasyprint.HTML(string=html).write_pdf()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _to_num(value):
    """Convert to float for Excel, handling None, Decimal, and str."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except (ValueError, TypeError):
            return None
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def _set_num_cell(ws, row: int, col: int, value) -> float | None:
    """Set a numeric cell value, returning the float or None."""
    num = _to_num(value)
    cell = ws.cell(row=row, column=col, value=num)
    cell.border = THIN_BORDER
    if num is not None:
        cell.number_format = "#,##0.00"
    return num
