"""Parse product import workbooks.

模板格式以「交标物料清单」为基准(参考佛山保利湖光玖棠项目清单):
表头行包含 `编号 / 使用部位 / 名称 / 品牌/供应商 / 型号(规格)及颜色 /
是否交付标准 / 是否集采 / 备注` 等列;`石材(ST)` 这类行是类目分组行,
其下编号形如 `ST.01` 的行为物料行。列按表头文字定位,左侧集采管理列
顺序或数量变化不影响解析。
"""

import re
from io import BytesIO

import openpyxl
import xlrd

# 交付清单常嵌入样板图片,原始文件可能达到数十 MB
MAX_IMPORT_FILE_BYTES = 80 * 1024 * 1024
# 单次确认导入的物料行上限,避免请求体过大且便于定位错误行
MAX_IMPORT_ITEMS = 1000

# 类目分组行形如「石材（ST）」:短名称 + 括号内字母/数字代码
_SECTION_PATTERN = re.compile(r"^(.{1,30}?)[（(]([A-Za-z0-9]{1,8})[)）]\s*$")
# 品牌列常见无值占位
_BRAND_EMPTY_TOKENS = {"", "\\", "/", "不作指定", "不指定", "无"}
_YES_TOKENS = {"是", "yes", "y", "true", "1"}
_NO_TOKENS = {"否", "no", "n", "false", "0"}
_HEADER_SCAN_ROWS = 15


class ImportParseError(Exception):
    """Raised when an uploaded workbook cannot be parsed as the template."""


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return str(value)
    text = str(value)
    # 单元格内换行折叠为空格,避免把版式换行带进名称/规格
    text = re.sub(r"\s*[\r\n]+\s*", " ", text)
    return text.strip()


def _detect_format(file_name: str, content: bytes) -> str:
    if content.startswith(b"PK\x03\x04"):
        return "xlsx"
    if content.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "xls"
    lowered = file_name.lower()
    if lowered.endswith(".xlsx") or lowered.endswith(".xlsm"):
        return "xlsx"
    if lowered.endswith(".xls"):
        return "xls"
    raise ImportParseError("仅支持 .xls / .xlsx 格式的 Excel 文件")


def _iter_xls_sheets(content: bytes) -> list[tuple[str, list[list[str]]]]:
    try:
        workbook = xlrd.open_workbook(file_contents=content, on_demand=True)
    except Exception as error:
        raise ImportParseError(f"无法解析 .xls 文件：{error}") from error
    sheets: list[tuple[str, list[list[str]]]] = []
    for sheet_name in workbook.sheet_names():
        sheet = workbook.sheet_by_name(sheet_name)
        rows = [
            [_cell_text(sheet.cell_value(row_idx, col_idx)) for col_idx in range(sheet.ncols)]
            for row_idx in range(sheet.nrows)
        ]
        sheets.append((sheet_name, rows))
        workbook.unload_sheet(sheet_name)
    return sheets


def _iter_xlsx_sheets(content: bytes) -> list[tuple[str, list[list[str]]]]:
    try:
        workbook = openpyxl.load_workbook(BytesIO(content), read_only=True, data_only=True)
    except Exception as error:
        raise ImportParseError(f"无法解析 .xlsx 文件：{error}") from error
    sheets: list[tuple[str, list[list[str]]]] = []
    try:
        for sheet in workbook.worksheets:
            rows = [
                [_cell_text(value) for value in row]
                for row in sheet.iter_rows(values_only=True)
            ]
            sheets.append((sheet.title, rows))
    finally:
        workbook.close()
    return sheets


def _match_section(text: str) -> bool:
    return bool(_SECTION_PATTERN.match(text))


def _find_column(
    headers: list[str],
    *,
    exact: tuple[str, ...] = (),
    contains: tuple[str, ...] = (),
) -> int | None:
    for index, header in enumerate(headers):
        if header in exact:
            return index
    for index, header in enumerate(headers):
        if any(keyword in header for keyword in contains):
            return index
    return None


def _locate_header(
    sheets: list[tuple[str, list[list[str]]]],
) -> tuple[str, list[list[str]], int, dict[str, int | None]]:
    for sheet_name, rows in sheets:
        for row_index, row in enumerate(rows[:_HEADER_SCAN_ROWS]):
            code_index = _find_column(
                row, exact=("编号", "产品编号", "产品编号（系列）", "产品编号(系列)", "物料编号")
            )
            name_index = _find_column(
                row, exact=("名称", "产品名称", "物料名称")
            )
            if code_index is None or name_index is None:
                continue
            model_index = _find_column(row, exact=("型号", "产品型号"))
            spec_index = (
                _find_column(row, exact=("规格",), contains=("规格",))
                if model_index is not None
                else _find_column(row, contains=("型号", "规格"))
            )
            columns = {
                "code": code_index,
                "name": name_index,
                "model": model_index,
                "usage": _find_column(row, exact=("使用部位",)),
                "brand": _find_column(
                    row, exact=("品牌/供应商", "品牌", "供应商"), contains=("品牌",)
                ),
                "spec": spec_index,
                "delivery": _find_column(row, exact=("是否交付标准",)),
                "centralized": _find_column(row, exact=("是否集采",)),
                "remark": _find_column(row, exact=("备注",)),
            }
            return sheet_name, rows, row_index, columns
    raise ImportParseError("未找到包含「编号」「名称」的表头行，请核对文件格式")


def _cell(row: list[str], index: int | None) -> str:
    if index is None or index >= len(row):
        return ""
    return row[index]


def _blank_token(text: str) -> str:
    """清单里常用 \\ 或 / 占位,统一视为空。"""
    return "" if text.strip() in {"\\", "/"} else text


def _parse_flag(text: str) -> bool | None:
    normalized = text.strip().lower()
    if normalized in _YES_TOKENS:
        return True
    if normalized in _NO_TOKENS:
        return False
    return None


def _clean_brand(text: str) -> str | None:
    normalized = text.strip()
    normalized = re.sub(r"^参考品牌\s*[:：]?\s*", "", normalized).strip()
    if normalized.lower() in _BRAND_EMPTY_TOKENS or normalized in _BRAND_EMPTY_TOKENS:
        return None
    return normalized or None


def parse_product_import(file_name: str, content: bytes) -> dict:
    """解析上传的清单文件,返回 preview schema 可直接使用的 dict。"""
    if not content:
        raise ImportParseError("文件内容为空")
    if len(content) > MAX_IMPORT_FILE_BYTES:
        raise ImportParseError("文件大小超过 80MB 限制")
    file_format = _detect_format(file_name, content)
    sheets = (
        _iter_xlsx_sheets(content) if file_format == "xlsx" else _iter_xls_sheets(content)
    )
    sheet_name, rows, header_index, columns = _locate_header(sheets)

    items: list[dict] = []
    skipped: list[dict] = []
    section: str | None = None
    for row_index in range(header_index + 1, len(rows)):
        row = rows[row_index]
        row_no = row_index + 1  # Excel 行号(1 起),用于错误行定位
        if not any(row):
            continue
        code = _blank_token(_cell(row, columns["code"]))
        name = _cell(row, columns["name"])
        model = _blank_token(_cell(row, columns["model"]))
        usage = _blank_token(_cell(row, columns["usage"]))
        brand = _cell(row, columns["brand"])
        spec = _blank_token(_cell(row, columns["spec"]))
        remark = _blank_token(_cell(row, columns["remark"]))

        # 分组行:编号列有文本、其余物料字段为空
        if code and not any([name, model, usage, brand, spec, remark]):
            if _match_section(code):
                section = code
            else:
                skipped.append({"row_no": row_no, "reason": "非物料行（说明文字）"})
            continue
        # 编号与名称均无:说明文字、页脚备注等非物料行
        if not code and not name:
            skipped.append({"row_no": row_no, "reason": "非物料行（缺少编号和名称）"})
            continue

        error = None
        if not name:
            error = "缺少名称"
        items.append(
            {
                "row_no": row_no,
                "source_code": code or None,
                "section": section,
                "name": name or None,
                "model": model or None,
                "usage": usage or None,
                "brand_name": _clean_brand(brand),
                "spec": spec or None,
                "is_delivery_standard": _parse_flag(_cell(row, columns["delivery"])),
                "is_centralized": _parse_flag(_cell(row, columns["centralized"])),
                "remark": remark or None,
                "error": error,
            }
        )

    if not items:
        raise ImportParseError("文件中没有可导入的物料行")
    return {
        "file_name": file_name,
        "sheet_name": sheet_name,
        "rows": items,
        "skipped": skipped,
        "total": len(items),
    }


def generate_product_import_template() -> bytes:
    """生成标准产品导入 Excel 模板文件。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "物料清单"

    headers = [
        "编号",
        "名称",
        "型号",
        "规格",
        "品牌/供应商",
        "使用部位",
        "是否交付标准",
        "是否集采",
        "备注",
    ]
    ws.append(headers)

    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    header_fill = PatternFill(start_color="F2F4F7", end_color="F2F4F7", fill_type="solid")
    header_font = Font(name="Microsoft YaHei", size=11, bold=True, color="1F2937")
    section_fill = PatternFill(start_color="F9FAFB", end_color="F9FAFB", fill_type="solid")
    section_font = Font(name="Microsoft YaHei", size=10, bold=True, color="374151")
    data_font = Font(name="Microsoft YaHei", size=10, color="111827")
    thin_border = Border(
        left=Side(style="thin", color="E5E7EB"),
        right=Side(style="thin", color="E5E7EB"),
        top=Side(style="thin", color="E5E7EB"),
        bottom=Side(style="thin", color="E5E7EB"),
    )

    for col_num in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_num)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = thin_border
    ws.row_dimensions[1].height = 26

    sample_rows = [
        ["石材（ST）", "", "", "", "", "", "", "", ""],
        [
            "ST.01",
            "雅士白大理石",
            "YSB-800",
            "800x800mm",
            "保利石业",
            "客厅地面",
            "是",
            "是",
            "高光抛光面",
        ],
        [
            "ST.02",
            "爵士白踢脚线",
            "JSB-100",
            "100x800mm",
            "保利石业",
            "客餐厅踢脚线",
            "是",
            "否",
            "",
        ],
        ["洁具五金（JJ）", "", "", "", "", "", "", "", ""],
        [
            "JJ.01",
            "连体坐便器",
            "CW886B",
            "坑距305mm",
            "科勒",
            "主卫/次卫",
            "是",
            "是",
            "缓降盖板，节水静音",
        ],
        [
            "JJ.02",
            "面盆单孔龙头",
            "71120000",
            "出水嘴100mm",
            "汉斯格雅",
            "主卫台盆",
            "是",
            "是",
            "镀铬合金",
        ],
    ]

    for row_idx, row_data in enumerate(sample_rows, start=2):
        is_section = bool(_SECTION_PATTERN.match(row_data[0])) and not any(row_data[1:])
        ws.append(row_data)
        ws.row_dimensions[row_idx].height = 22
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.border = thin_border
            if is_section:
                cell.fill = section_fill
                cell.font = section_font
                cell.alignment = Alignment(horizontal="left", vertical="center")
            else:
                cell.font = data_font
                if col_idx in (1, 7, 8):
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                else:
                    cell.alignment = Alignment(horizontal="left", vertical="center")

    col_widths = {
        "A": 16,  # 编号
        "B": 24,  # 名称
        "C": 18,  # 型号
        "D": 22,  # 规格
        "E": 18,  # 品牌/供应商
        "F": 18,  # 使用部位
        "G": 15,  # 是否交付标准
        "H": 12,  # 是否集采
        "I": 24,  # 备注
    }
    for col_letter, width in col_widths.items():
        ws.column_dimensions[col_letter].width = width

    output = BytesIO()
    wb.save(output)
    return output.getvalue()

