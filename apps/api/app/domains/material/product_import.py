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
            code_index = _find_column(row, exact=("编号",))
            name_index = _find_column(row, exact=("名称",))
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
                "brand": _find_column(row, exact=("品牌/供应商", "品牌"), contains=("品牌",)),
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
