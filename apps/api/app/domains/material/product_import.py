"""Parse product import workbooks.

模板格式以「交标物料清单」为基准(参考佛山保利湖光玖棠项目清单):
表头行包含 `编号 / 使用部位 / 名称 / 品牌/供应商 / 型号(规格)及颜色 /
是否交付标准 / 是否集采 / 备注` 等列;`石材(ST)` 这类行是类目分组行,
其下编号形如 `ST.01` 的行为物料行。列按表头文字定位,左侧集采管理列
顺序或数量变化不影响解析。
"""

import math
import re
import zipfile
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import PurePosixPath

import openpyxl
import xlrd

from app.domains.material.validity import current_business_date

# 交付清单常嵌入样板图片,原始文件可能达到数十 MB
MAX_IMPORT_FILE_BYTES = 80 * 1024 * 1024
# ZIP 包解压后最大允许解压字节数与文件数，防止 Zip Bomb 攻击
MAX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024
MAX_UNCOMPRESSED_FILES = 2000
# 单次确认导入的物料行上限,避免请求体过大且便于定位错误行
MAX_IMPORT_ITEMS = 1000

# 支持的产品图片扩展名
_SUPPORTED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}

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
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        if math.isfinite(value):
            if value.is_integer():
                return str(int(value))
            if 1e-6 <= abs(value) < 1e14:
                # 去除 Excel / xlrd 读出的 IEEE-754 尾数噪声（如 300.29999999999995 -> 300.3），
                # 同时保留真实三位小数（如 123.456）不被误截断。
                cleaned = Decimal(f"{value:.14g}")
                if cleaned == cleaned.to_integral_value():
                    return str(int(cleaned))
                return format(cleaned.normalize(), "f")
        return str(value)
    text = str(value)
    # 单元格内换行折叠为空格,避免把版式换行带进名称/规格
    text = re.sub(r"\s*[\r\n]+\s*", " ", text)
    return text.strip()


def _detect_format(file_name: str, content: bytes) -> str:
    if content.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(BytesIO(content)) as zf:
                names = set(zf.namelist())
                if "[Content_Types].xml" in names:
                    return "xlsx"
                return "zip"
        except Exception:
            pass
        return "zip"
    if content.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "xls"
    lowered = file_name.lower()
    if lowered.endswith(".zip"):
        return "zip"
    if lowered.endswith(".xlsx") or lowered.endswith(".xlsm"):
        return "xlsx"
    if lowered.endswith(".xls"):
        return "xls"
    raise ImportParseError("仅支持 .zip / .xlsx / .xls 格式的文件")


def _xls_cell_text(workbook: xlrd.Book, cell: xlrd.sheet.Cell) -> str:
    if cell.ctype == xlrd.XL_CELL_DATE:
        try:
            return xlrd.xldate_as_datetime(cell.value, workbook.datemode).date().isoformat()
        except Exception:
            return _cell_text(cell.value)
    return _cell_text(cell.value)


def _iter_xls_sheets(content: bytes) -> list[tuple[str, list[list[str]]]]:
    try:
        workbook = xlrd.open_workbook(file_contents=content, on_demand=True)
    except Exception as error:
        raise ImportParseError(f"无法解析 .xls 文件：{error}") from error
    sheets: list[tuple[str, list[list[str]]]] = []
    for sheet_name in workbook.sheet_names():
        sheet = workbook.sheet_by_name(sheet_name)
        rows = [
            [
                _xls_cell_text(workbook, sheet.cell(row_idx, col_idx))
                for col_idx in range(sheet.ncols)
            ]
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
    exclude: set[int] | None = None,
) -> int | None:
    excluded = exclude or set()
    for index, header in enumerate(headers):
        if index in excluded:
            continue
        if header in exact:
            return index
    for index, header in enumerate(headers):
        if index in excluded:
            continue
        if any(keyword in header for keyword in contains):
            return index
    return None


def _unpack_zip_import(
    content: bytes,
) -> tuple[str, bytes, dict[str, tuple[str, bytes]]]:
    """安全解压 ZIP 包，返回 (excel_filename, excel_bytes, images_map)。

    images_map 建立了多重维度的 key 映射，方便按路径、文件名、无后缀 stem、去特殊字符编号匹配。
    严格防御 Zip Slip 路径穿越与 Zip Bomb 空间耗尽。
    """
    try:
        zf = zipfile.ZipFile(BytesIO(content))
    except Exception as error:
        raise ImportParseError(f"无法解压 ZIP 文件：{error}") from error

    excel_file: tuple[str, bytes] | None = None
    images_raw: list[tuple[str, bytes]] = []
    total_uncompressed = 0

    with zf:
        infolist = zf.infolist()
        if len(infolist) > MAX_UNCOMPRESSED_FILES:
            raise ImportParseError(f"ZIP 包内文件过多（超过 {MAX_UNCOMPRESSED_FILES} 个）")

        for info in infolist:
            if info.is_dir():
                continue

            raw_path = info.filename.replace("\\", "/")
            posix_path = PurePosixPath(raw_path)

            # Zip Slip 防御：拒绝绝对路径与包含 '..' 的路径
            if posix_path.is_absolute() or ".." in posix_path.parts:
                raise ImportParseError(f"ZIP 包包含非法路径：{info.filename}")

            # 忽略系统文件与隐藏文件（如 MacOS 的 __MACOSX、.DS_Store 等）
            if any(part == "__MACOSX" or part.startswith(".") for part in posix_path.parts):
                continue

            total_uncompressed += info.file_size
            if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
                raise ImportParseError("ZIP 包解压后总大小超过 200MB 限制")

            data = zf.read(info)
            suffix = posix_path.suffix.lower()

            if suffix in (".xlsx", ".xls"):
                if excel_file is None:
                    excel_file = (posix_path.name, data)
                else:
                    curr_name = excel_file[0]
                    # 优先选择名称中含有「清单」「物料」「产品」的工作簿
                    keyword_match = any(
                        kw in posix_path.name for kw in ("清单", "物料", "产品")
                    )
                    curr_keyword_match = any(
                        kw in curr_name for kw in ("清单", "物料", "产品")
                    )
                    if keyword_match and not curr_keyword_match:
                        excel_file = (posix_path.name, data)
            elif suffix in _SUPPORTED_IMAGE_EXTS:
                images_raw.append((posix_path.as_posix(), data))

    if not excel_file:
        raise ImportParseError("ZIP 压缩包内未找到 .xlsx 或 .xls 格式的物料清单文件")

    # 构建多维度图片索引
    images_map: dict[str, tuple[str, bytes]] = {}
    for path_str, data in images_raw:
        p = PurePosixPath(path_str)
        filename = p.name
        stem = p.stem
        entry = (filename, data)
        # 1. 相对路径小写 (如 "images/st01.png")
        images_map[path_str.lower()] = entry
        # 2. 纯文件名小写 (如 "st01.png")
        images_map[filename.lower()] = entry
        # 3. 无扩展名小写 (如 "st01")
        images_map[stem.lower()] = entry
        # 4. 去除标点空格小写 (如 "st.01" -> "st01")
        norm_key = re.sub(r"[\s\.\-_/]", "", stem).lower()
        if norm_key:
            images_map[norm_key] = entry

    return excel_file[0], excel_file[1], images_map


def _match_image(
    specified_image: str,
    code: str,
    name: str,
    images_map: dict[str, tuple[str, bytes]],
) -> tuple[str, bytes] | None:
    """双重策略匹配产品图片：优先根据 Excel 指定文件名，其次根据物料编号与产品名称。"""
    if not images_map:
        return None

    # 1. 优先使用 Excel「产品图片」列指定的路径或名称
    if specified_image:
        clean = specified_image.strip().replace("\\", "/")
        p = PurePosixPath(clean)
        candidates = [
            clean.lower(),
            p.name.lower(),
            p.stem.lower(),
            re.sub(r"[\s\.\-_/]", "", p.stem).lower(),
        ]
        for c in candidates:
            if c in images_map:
                return images_map[c]

    # 2. 尝试按物料编号匹配 (如 "ST.01" 匹配 "st01.png" 或 "ST.01.jpg")
    if code:
        clean_code = code.strip()
        candidates = [
            clean_code.lower(),
            re.sub(r"[\s\.\-_/]", "", clean_code).lower(),
        ]
        for c in candidates:
            if c and c in images_map:
                return images_map[c]

    # 3. 尝试按产品名称匹配 (如 "雅士白大理石" 匹配 "雅士白大理石.png")
    if name:
        clean_name = name.strip().lower()
        if clean_name in images_map:
            return images_map[clean_name]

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
            image_index = _find_column(
                row,
                exact=("产品图片", "图片", "图片文件名", "图片文件", "主图", "产品主图"),
                contains=("图片",),
            )
            valid_until_index = _find_column(
                row,
                exact=(
                    "有效期",
                    "有效期至",
                    "有效日期",
                    "有效日期至",
                    "截止日期",
                    "过期日期",
                    "到期日期",
                    "到期日",
                ),
                contains=("有效期", "有效日期", "到期日期"),
            )
            price_index = _find_column(
                row,
                exact=(
                    "价格",
                    "价格（元）",
                    "价格(元)",
                    "单价",
                    "单价（元）",
                    "单价(元)",
                    "集采价",
                    "集采价（元）",
                    "集采价(元)",
                    "参考价",
                    "参考价（元）",
                    "参考价(元)",
                    "报价",
                    "报价（元）",
                    "报价(元)",
                ),
                contains=("价格", "单价", "集采价", "参考价"),
                exclude={valid_until_index} if valid_until_index is not None else None,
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
                "price": price_index,
                "valid_until": valid_until_index,
                "image": image_index,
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


_PRICE_PATTERN = re.compile(r"^\d+(\.\d{1,2})?$")
_DATE_SEP_PATTERN = re.compile(r"^(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?(?:[\sT].*)?$")
_DATE_COMPACT_PATTERN = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
_EXCEL_SERIAL_PATTERN = re.compile(r"^(\d{5})(?:\.\d+)?$")
# Excel 1900 日期体系（含 1900-02-29 历史闰年偏移）：2000-01-01 ~ 2099-12-31
_EXCEL_EPOCH = date(1899, 12, 30)
_MIN_EXCEL_DATE_SERIAL = 36526
_MAX_EXCEL_DATE_SERIAL = 73050
_MAX_PRICE = Decimal("9999999999.99")


def parse_price_text(raw: str | None) -> tuple[Decimal | None, str | None]:
    """解析导入价格文本，返回 (Decimal | None, error_message | None)。"""
    text = _blank_token((raw or "").strip())
    if not text:
        return None, None
    cleaned = re.sub(r"[¥￥,\s元]", "", text)
    if not cleaned:
        return None, None
    if not _PRICE_PATTERN.match(cleaned):
        return None, "价格必须是大于等于 0 的数字，最多保留两位小数"
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None, "价格格式无效"
    if value < 0 or value > _MAX_PRICE:
        return None, "价格超出有效范围"
    return value.quantize(Decimal("0.01")), None


def parse_valid_until_text(raw: str | None) -> tuple[date | None, str | None]:
    """解析导入有效期文本，返回 (date | None, error_message | None)。"""
    text = _blank_token((raw or "").strip())
    if not text:
        return None, None
    match = _DATE_SEP_PATTERN.match(text) or _DATE_COMPACT_PATTERN.match(text)
    if match:
        year, month, day = (int(part) for part in match.groups())
        try:
            parsed = date(year, month, day)
        except ValueError:
            return None, "有效期不是合法日期"
        return parsed, None
    serial_match = _EXCEL_SERIAL_PATTERN.match(text)
    if serial_match:
        serial = int(serial_match.group(1))
        if _MIN_EXCEL_DATE_SERIAL <= serial <= _MAX_EXCEL_DATE_SERIAL:
            return _EXCEL_EPOCH + timedelta(days=serial), None
    return None, "有效期格式无效，请使用 YYYY-MM-DD"


def parse_product_import(
    file_name: str,
    content: bytes,
    *,
    require_price_and_validity: bool = False,
) -> dict:
    """解析上传的清单文件或 ZIP 压缩包,返回 preview schema 可直接使用的 dict。"""
    if not content:
        raise ImportParseError("文件内容为空")
    if len(content) > MAX_IMPORT_FILE_BYTES:
        raise ImportParseError("文件大小超过 80MB 限制")
    file_format = _detect_format(file_name, content)

    images_map: dict[str, tuple[str, bytes]] = {}
    if file_format == "zip":
        excel_name, excel_bytes, images_map = _unpack_zip_import(content)
        excel_format = _detect_format(excel_name, excel_bytes)
        sheets = (
            _iter_xlsx_sheets(excel_bytes)
            if excel_format == "xlsx"
            else _iter_xls_sheets(excel_bytes)
        )
    else:
        sheets = (
            _iter_xlsx_sheets(content) if file_format == "xlsx" else _iter_xls_sheets(content)
        )
    sheet_name, rows, header_index, columns = _locate_header(sheets)

    today = current_business_date()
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
        price_raw = _blank_token(_cell(row, columns.get("price")))
        valid_until_raw = _blank_token(_cell(row, columns.get("valid_until")))
        specified_image = _blank_token(_cell(row, columns.get("image")))
        remark = _blank_token(_cell(row, columns["remark"]))

        # 分组行:编号列有文本、其余物料字段为空
        if code and not any(
            [name, model, usage, brand, spec, price_raw, valid_until_raw, specified_image, remark]
        ):
            if _match_section(code):
                section = code
            else:
                skipped.append({"row_no": row_no, "reason": "非物料行（说明文字）"})
            continue
        # 编号与名称均无:说明文字、页脚备注等非物料行
        if not code and not name:
            skipped.append({"row_no": row_no, "reason": "非物料行（缺少编号和名称）"})
            continue

        row_errors: list[str] = []
        if not name:
            row_errors.append("缺少名称")

        parsed_price, price_err = parse_price_text(price_raw)
        if price_err:
            row_errors.append(price_err)
        elif require_price_and_validity and parsed_price is None:
            row_errors.append("缺少价格")

        parsed_valid_until, validity_err = parse_valid_until_text(valid_until_raw)
        if validity_err:
            row_errors.append(validity_err)
        elif parsed_valid_until is None:
            if require_price_and_validity:
                row_errors.append("缺少有效期")
        elif parsed_valid_until < today:
            row_errors.append("有效期不能早于今天")

        matched = _match_image(specified_image, code, name, images_map)
        image_filename = matched[0] if matched else (specified_image or None)
        raw_image_bytes = matched[1] if matched else None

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
                "price": (
                    f"{parsed_price:.2f}"
                    if parsed_price is not None
                    else (price_raw or None)
                ),
                "valid_until": (
                    parsed_valid_until.isoformat()
                    if parsed_valid_until is not None
                    else (valid_until_raw or None)
                ),
                "image_filename": image_filename,
                "is_delivery_standard": _parse_flag(_cell(row, columns["delivery"])),
                "is_centralized": _parse_flag(_cell(row, columns["centralized"])),
                "remark": remark or None,
                "error": "；".join(row_errors) if row_errors else None,
                "_raw_image_bytes": raw_image_bytes,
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
        "价格（元）",
        "有效期",
        "使用部位",
        "产品图片",
        "是否交付标准",
        "是否集采",
        "备注",
    ]
    ws.append(headers)

    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.worksheet.datavalidation import DataValidation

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

    sample_valid_until = current_business_date() + timedelta(days=365)
    sample_rows = [
        ["石材（ST）", "", "", "", "", "", "", "", "", "", "", ""],
        [
            "ST.01",
            "雅士白大理石",
            "YSB-800",
            "800x800mm",
            "保利石业",
            380.00,
            sample_valid_until,
            "客厅地面",
            "images/ST01.png",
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
            85.00,
            sample_valid_until,
            "客餐厅踢脚线",
            "images/ST02.png",
            "是",
            "否",
            "",
        ],
        ["洁具五金（JJ）", "", "", "", "", "", "", "", "", "", "", ""],
        [
            "JJ.01",
            "连体坐便器",
            "CW886B",
            "坑距305mm",
            "科勒",
            1299.00,
            sample_valid_until,
            "主卫/次卫",
            "",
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
            680.00,
            sample_valid_until,
            "主卫台盆",
            "",
            "是",
            "是",
            "镀铬合金",
        ],
    ]

    for row_idx, row_data in enumerate(sample_rows, start=2):
        is_section = bool(_SECTION_PATTERN.match(str(row_data[0]))) and not any(row_data[1:])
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
                if col_idx == 6:
                    cell.number_format = "0.00"
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                elif col_idx == 7:
                    cell.number_format = "yyyy-mm-dd"
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                elif col_idx in (1, 10, 11):
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                else:
                    cell.alignment = Alignment(horizontal="left", vertical="center")

    # 预设后续填报行的数字/日期格式与数据校验，便于 Excel / WPS 规范录入
    price_validation = DataValidation(
        type="decimal",
        operator="greaterThanOrEqual",
        formula1="0",
        allow_blank=True,
        showInputMessage=True,
        showErrorMessage=True,
    )
    price_validation.promptTitle = "价格（元）"
    price_validation.prompt = "请输入大于等于 0 的价格（最多保留两位小数），供应商上传必填"
    price_validation.errorTitle = "价格格式错误"
    price_validation.error = "价格必须是大于等于 0 的数字"
    ws.add_data_validation(price_validation)
    price_validation.add("F2:F1000")

    date_validation = DataValidation(
        type="date",
        operator="between",
        formula1="DATE(2000,1,1)",
        formula2="DATE(2099,12,31)",
        allow_blank=True,
        showInputMessage=True,
        showErrorMessage=True,
    )
    date_validation.promptTitle = "有效期（选择或输入日期）"
    date_validation.prompt = (
        "请选择或输入有效日期（YYYY-MM-DD），供应商上传必填；过期后产品不可使用"
    )
    date_validation.errorTitle = "有效期格式错误"
    date_validation.error = "请输入有效日期，格式为 YYYY-MM-DD"
    ws.add_data_validation(date_validation)
    date_validation.add("G2:G1000")

    for row_idx in range(len(sample_rows) + 2, 202):
        ws.cell(row=row_idx, column=6).number_format = "0.00"
        ws.cell(row=row_idx, column=7).number_format = "yyyy-mm-dd"

    col_widths = {
        "A": 16,  # 编号
        "B": 24,  # 名称
        "C": 18,  # 型号
        "D": 22,  # 规格
        "E": 18,  # 品牌/供应商
        "F": 14,  # 价格（元）
        "G": 16,  # 有效期
        "H": 18,  # 使用部位
        "I": 20,  # 产品图片
        "J": 15,  # 是否交付标准
        "K": 12,  # 是否集采
        "L": 24,  # 备注
    }
    for col_letter, width in col_widths.items():
        ws.column_dimensions[col_letter].width = width

    output = BytesIO()
    wb.save(output)
    return output.getvalue()


def _generate_sample_image(
    bg_color: tuple[int, int, int] = (245, 245, 245),
    border_color: tuple[int, int, int] = (200, 200, 200),
) -> bytes:
    """生成示范占位 PNG 图片。"""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (200, 200), bg_color)
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, 199, 199], outline=border_color, width=2)
    draw.line([0, 0, 199, 199], fill=border_color, width=1)
    draw.line([0, 199, 199, 0], fill=border_color, width=1)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def generate_product_import_template_zip() -> bytes:
    """生成包含物料清单 Excel 和示范图片目录的标准 ZIP 包。"""
    excel_bytes = generate_product_import_template()
    img1 = _generate_sample_image(bg_color=(245, 245, 245), border_color=(200, 200, 200))
    img2 = _generate_sample_image(bg_color=(235, 240, 245), border_color=(180, 190, 205))

    readme_text = (
        "产品导入压缩包使用说明：\r\n\r\n"
        "1. 物料清单.xlsx 为基础信息表，请勿修改表头名称；\r\n"
        "2. 供应商上传产品时必须填写「价格（元）」和「有效期」"
        "（YYYY-MM-DD，亦可在上传预览中通过日期选择器调整）；\r\n"
        "   超过有效期日期的产品将自动变为过期产品，不能再被项目或选品使用；\r\n"
        "3. images/ 目录用于存放产品主图，支持 .png / .jpg / .jpeg / .webp 格式；\r\n"
        "4. 图片关联规则（满足其一即可）：\r\n"
        "   - 在 Excel「产品图片」列填写图片相对路径或文件名"
        "（如 images/ST01.png 或 ST01.png）；\r\n"
        "   - 直接将图片命名为物料编号（如 ST.01.png）；\r\n"
        "   - 将图片命名为产品名称（如 雅士白大理石.png）；\r\n"
        "5. 将编辑好的物料清单和 images 文件夹打包为 .zip 压缩包上传即可。\r\n"
    )

    zip_buf = BytesIO()
    with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("物料清单.xlsx", excel_bytes)
        zf.writestr("images/ST01.png", img1)
        zf.writestr("images/ST02.png", img2)
        zf.writestr("使用说明.txt", readme_text.encode("utf-8"))

    return zip_buf.getvalue()


def unpack_images_zip(content: bytes) -> list[tuple[str, bytes]]:
    """安全解压纯图片 ZIP 压缩包，返回 [(filename, image_bytes)] 列表。

    严格防御 Zip Slip 路径穿越与 Zip Bomb 空间耗尽。
    仅提取支持的图片扩展名（.png, .jpg, .jpeg, .webp）。
    """
    if not content:
        raise ImportParseError("上传文件内容为空")
    if len(content) > MAX_IMPORT_FILE_BYTES:
        raise ImportParseError("文件大小超过 80MB 限制")
    try:
        zf = zipfile.ZipFile(BytesIO(content))
    except Exception as error:
        raise ImportParseError(f"无法解压 ZIP 文件：{error}") from error

    images_raw: list[tuple[str, bytes]] = []
    total_uncompressed = 0

    with zf:
        infolist = zf.infolist()
        if len(infolist) > MAX_UNCOMPRESSED_FILES:
            raise ImportParseError(f"ZIP 包内文件过多（超过 {MAX_UNCOMPRESSED_FILES} 个）")

        for info in infolist:
            if info.is_dir():
                continue

            raw_path = info.filename.replace("\\", "/")
            posix_path = PurePosixPath(raw_path)

            if posix_path.is_absolute() or ".." in posix_path.parts:
                raise ImportParseError(f"ZIP 包包含非法路径：{info.filename}")

            if any(part == "__MACOSX" or part.startswith(".") for part in posix_path.parts):
                continue

            total_uncompressed += info.file_size
            if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
                raise ImportParseError("ZIP 包解压后总大小超过 200MB 限制")

            suffix = posix_path.suffix.lower()
            if suffix in _SUPPORTED_IMAGE_EXTS:
                data = zf.read(info)
                images_raw.append((posix_path.name, data))

    if not images_raw:
        raise ImportParseError(
            "ZIP 压缩包内未找到支持的图片文件（支持 .png / .jpg / .jpeg / .webp）"
        )

    return images_raw

