"""商品保真一致率评测核心库（M4-5 / 阶段 B1，§0.2 结果层）。

纯函数集中于此：对比拼图（输出图 + 各绑定家具 appearance_ref）、辅助量化指标
（颜色直方图相关 / SSIM 近似）、人工评审行装配、评测目录解析与三阶段跑批编排。
CLI 壳（run/build 脚本）只做 I/O。
与 eval_lib 同方向：import domain 公开函数，domain 不 import 本库——评测是旁路工具。

设计约束：
- **混合度量**（用户定案）：辅助指标仅供人工参考，「可辨认一致」最终以人工逐项判定
  为准；指标不作为自动判定阈值（与「可辨认一致」相关性未经验证）。
- **确定性**：拼图布局/标签顺序按 slot_id 字典序，同输入必同输出（可复现、可对账）。
- **脱敏**：评审行以 alias/slot 引用，绝不暴露内部 DB id（§11）。

评审三态（复用 build_annotation_sheet 约定）：1=可辨认一致 / 0=不一致 / 留白=未评。
"""

from __future__ import annotations

import hashlib
import io
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from PIL import Image, ImageOps

# 评审表评分词表（三态；留白=未评，复用 annotation sheet 约定）
FIDELITY_SCORES = ("1", "0", "")
#: 拼图单元格边长（输出图 + 各 appearance_ref 统一缩放到该尺寸）
CELL_PX = 256
#: 拼图背景色（中性灰，避免干扰外观判读）
_SHEET_BG = (245, 245, 245)


@dataclass(frozen=True)
class FidelityRef:
    """单件绑定家具的 appearance_ref 评测输入。"""

    slot_id: str
    furniture_name: str
    delivery_kind: str  # primary | contact_sheet（provenance 来源，供评审标注）
    ref_bytes: bytes  # appearance_ref 图像字节（webp/png）


@dataclass(frozen=True)
class FidelityCase:
    """单样本：输出图 + 各绑定家具 appearance_ref。"""

    case_alias: str  # 脱敏别名（不暴露 DB id）
    output_bytes: bytes  # 渲染输出图字节
    refs: tuple[FidelityRef, ...]


def _decode(data: bytes) -> Image.Image:
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        return ImageOps.exif_transpose(image).convert("RGB")


def color_histogram_correlation(a: bytes, b: bytes, *, bins: int = 16) -> float:
    """两图 RGB 颜色直方图相关性（[-1,1]，越高颜色分布越接近）。

    辅助指标：商品保真首先体现在颜色/材质。直方图对位置/构图不敏感，
    只反映整体配色接近度——供人工参考，不作判定阈值。
    """
    img_a = _decode(a).resize((CELL_PX, CELL_PX), Image.Resampling.LANCZOS)
    img_b = _decode(b).resize((CELL_PX, CELL_PX), Image.Resampling.LANCZOS)
    hist_a = img_a.histogram()
    hist_b = img_b.histogram()
    n = len(hist_a)
    mean_a = sum(hist_a) / n
    mean_b = sum(hist_b) / n
    num = sum((hist_a[i] - mean_a) * (hist_b[i] - mean_b) for i in range(n))
    den_a = math.sqrt(sum((hist_a[i] - mean_a) ** 2 for i in range(n)))
    den_b = math.sqrt(sum((hist_b[i] - mean_b) ** 2 for i in range(n)))
    if den_a == 0 or den_b == 0:
        return 0.0
    return num / (den_a * den_b)


def mse_similarity(a: bytes, b: bytes) -> float:
    """两图均方误差归一化相似度（[0,1]，越高越像）。

    辅助指标：对整体明暗/结构接近度敏感。位置未对齐时偏低——故仅参考。
    """
    img_a = _decode(a).resize((CELL_PX, CELL_PX), Image.Resampling.LANCZOS)
    img_b = _decode(b).resize((CELL_PX, CELL_PX), Image.Resampling.LANCZOS)
    pa = img_a.tobytes()
    pb = img_b.tobytes()
    n = len(pa)
    if n == 0:
        return 0.0
    mse = sum((pa[i] - pb[i]) ** 2 for i in range(n)) / n
    # 归一：MSE 上界 255²，转 [0,1] 相似度
    return max(0.0, 1.0 - math.sqrt(mse) / 255.0)


def build_fidelity_sheet_image(case: FidelityCase) -> bytes:
    """把输出图 + 各 appearance_ref 拼成一张对比图（PNG 字节）。

    布局确定性：第一格=输出图，其后各格=appearance_ref（按 slot_id 字典序）；
    网格 cols=ceil(sqrt(n+1))，白底单元格 contain 居中。无字体渲染（纯图），
    避免字体栅格差异导致不可复现。
    """
    ordered = sorted(case.refs, key=lambda r: r.slot_id)
    cells: list[Image.Image] = [_decode(case.output_bytes)]
    for ref in ordered:
        cells.append(_decode(ref.ref_bytes))
    n = len(cells)
    cols = max(1, math.ceil(math.sqrt(n)))
    rows = max(1, math.ceil(n / cols))
    sheet = Image.new("RGB", (cols * CELL_PX, rows * CELL_PX), _SHEET_BG)
    for index, cell_img in enumerate(cells):
        contained = ImageOps.contain(
            cell_img, (CELL_PX, CELL_PX), method=Image.Resampling.LANCZOS
        )
        col = index % cols
        row = index // cols
        x = col * CELL_PX + (CELL_PX - contained.width) // 2
        y = row * CELL_PX + (CELL_PX - contained.height) // 2
        sheet.paste(contained, (x, y))
    output = io.BytesIO()
    sheet.save(output, format="PNG", optimize=True)
    return output.getvalue()


def review_rows(case: FidelityCase) -> list[dict[str, str]]:
    """生成人工评审行（每绑定家具一行），含辅助指标供参考。

    列：case_alias / slot_id / furniture_name / delivery_kind /
    color_hist_corr / mse_sim / score(留白待评) / note。
    指标对「输出图 vs 该家具 appearance_ref」计算（输出图未裁 bbox，故为粗参考）。
    """
    rows: list[dict[str, str]] = []
    for ref in sorted(case.refs, key=lambda r: r.slot_id):
        corr = color_histogram_correlation(case.output_bytes, ref.ref_bytes)
        sim = mse_similarity(case.output_bytes, ref.ref_bytes)
        rows.append(
            {
                "case_alias": case.case_alias,
                "slot_id": ref.slot_id,
                "furniture_name": ref.furniture_name,
                "delivery_kind": ref.delivery_kind,
                "color_hist_corr": f"{corr:.4f}",
                "mse_sim": f"{sim:.4f}",
                "score": "",  # 人工填 1/0
                "note": "",
            }
        )
    return rows


def fidelity_rate(rows: list[dict[str, str]]) -> float | None:
    """一致率 = 评 1 行数 / 已评行数；无已评行返回 None（不猜测）。

    结果层指标（§0.2）：固定样本集上「输出图家具与绑定商品的可辨认一致率」，
    人工评审（score 列）为唯一判定来源。
    """
    scored = [r for r in rows if r.get("score") in ("1", "0")]
    if not scored:
        return None
    hits = sum(1 for r in scored if r["score"] == "1")
    return hits / len(scored)


def case_content_hash(case: FidelityCase) -> str:
    """样本内容 hash（输出图 + 各 ref 字节），用于 run 对账/复现核对。"""
    hasher = hashlib.sha256()
    hasher.update(case.output_bytes)
    for ref in sorted(case.refs, key=lambda r: r.slot_id):
        hasher.update(ref.slot_id.encode("utf-8"))
        hasher.update(ref.ref_bytes)
    return hasher.hexdigest()


EVAL_CATALOG_SCHEMA = "appearance-fidelity-eval-v1"
SHEET_MANIFEST_NAME = "sheet_manifest.json"
_FORBIDDEN_CATALOG_KEYS = frozenset(
    {"plan_id", "planId", "city", "community_name", "communityName", "address"}
)


class FidelityEvalError(ValueError):
    """评测目录或三阶段跑批失败（fail-closed）。"""


@dataclass(frozen=True)
class EvalRefSpec:
    slot_id: str
    furniture_name: str
    delivery_kind: str
    ref_image: str


@dataclass(frozen=True)
class EvalCaseSpec:
    case_alias: str
    source_model: str
    refs: tuple[EvalRefSpec, ...]
    output_image: str | None = None


class FidelityStages(Protocol):
    """派生 → 编译 → 渲染。实现可 fake（CI）或接真实链路。"""

    def derive(self, spec: EvalCaseSpec) -> tuple[FidelityRef, ...]: ...

    def compile(self, spec: EvalCaseSpec, refs: tuple[FidelityRef, ...]) -> str: ...

    def render(self, spec: EvalCaseSpec, compile_token: str) -> bytes: ...


@dataclass
class FakeFidelityStages:
    """CI / 无供应商额度：读目录中的 appearance_ref，合成确定性输出图。"""

    root: Path
    outputs: dict[str, bytes] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)

    def derive(self, spec: EvalCaseSpec) -> tuple[FidelityRef, ...]:
        self.calls.append(f"derive:{spec.case_alias}")
        source = self.root / spec.source_model
        if not source.is_file():
            raise FidelityEvalError(f"派生源文件缺失: {spec.source_model}")
        refs: list[FidelityRef] = []
        for item in spec.refs:
            path = self.root / item.ref_image
            try:
                payload = path.read_bytes()
            except OSError as error:
                raise FidelityEvalError(
                    f"appearance_ref 无法读取: {item.ref_image}"
                ) from error
            if not payload:
                raise FidelityEvalError(f"appearance_ref 为空: {item.ref_image}")
            refs.append(
                FidelityRef(
                    slot_id=item.slot_id,
                    furniture_name=item.furniture_name,
                    delivery_kind=item.delivery_kind,
                    ref_bytes=payload,
                )
            )
        if not refs:
            raise FidelityEvalError(f"{spec.case_alias} 缺少 appearance_ref")
        return tuple(refs)

    def compile(self, spec: EvalCaseSpec, refs: tuple[FidelityRef, ...]) -> str:
        del refs
        self.calls.append(f"compile:{spec.case_alias}")
        return f"compiled:{spec.case_alias}"

    def render(self, spec: EvalCaseSpec, compile_token: str) -> bytes:
        del compile_token
        self.calls.append(f"render:{spec.case_alias}")
        if spec.case_alias in self.outputs:
            return self.outputs[spec.case_alias]
        if spec.output_image:
            path = self.root / spec.output_image
            try:
                payload = path.read_bytes()
            except OSError as error:
                raise FidelityEvalError(f"渲染输出图无法读取: {spec.output_image}") from error
            if not payload:
                raise FidelityEvalError(f"渲染输出图为空: {spec.output_image}")
            return payload
        return _placeholder_png(spec.case_alias)


@dataclass(frozen=True)
class FidelityEvalResult:
    sheet_manifest: dict
    case_hashes: dict[str, str]


def parse_eval_catalog(document: dict, *, root: Path) -> tuple[EvalCaseSpec, ...]:
    """解析并校验评测目录；按 case_alias 排序。root 仅作路径语义，不在此读文件。"""
    del root
    _assert_catalog_desensitized(document)
    if document.get("schema_version") != EVAL_CATALOG_SCHEMA:
        raise FidelityEvalError("评测目录 schema_version 无效")
    raw_cases = document.get("cases")
    if not isinstance(raw_cases, list) or not raw_cases:
        raise FidelityEvalError("评测目录 cases 为空")
    specs: list[EvalCaseSpec] = []
    seen: set[str] = set()
    for raw in raw_cases:
        if not isinstance(raw, dict):
            raise FidelityEvalError("评测 case 无效")
        alias = str(raw.get("case_alias") or "").strip()
        source = str(raw.get("source_model") or "").strip()
        if not alias or not source:
            raise FidelityEvalError("评测 case 缺少 case_alias 或 source_model")
        if alias in seen:
            raise FidelityEvalError(f"重复 case_alias: {alias}")
        seen.add(alias)
        refs = _parse_ref_specs(raw.get("refs"))
        output_image = raw.get("output_image")
        if output_image is not None:
            output_image = str(output_image)
        specs.append(
            EvalCaseSpec(
                case_alias=alias,
                source_model=source,
                refs=refs,
                output_image=output_image,
            )
        )
    return tuple(sorted(specs, key=lambda item: item.case_alias))


def run_fidelity_eval(
    specs: tuple[EvalCaseSpec, ...],
    *,
    stages: FidelityStages,
    out_root: Path,
) -> FidelityEvalResult:
    """对每个 case 依次 derive→compile→render，写出 sheet CLI 可消费的目录。"""
    if not specs:
        raise FidelityEvalError("评测 cases 为空")
    out_root.mkdir(parents=True, exist_ok=True)
    manifest_cases: list[dict] = []
    hashes: dict[str, str] = {}
    for spec in specs:
        refs = stages.derive(spec)
        token = stages.compile(spec, refs)
        output_bytes = stages.render(spec, token)
        if not output_bytes:
            raise FidelityEvalError(f"{spec.case_alias} 渲染输出为空")
        case_dir = out_root / "cases" / spec.case_alias
        refs_dir = case_dir / "refs"
        refs_dir.mkdir(parents=True, exist_ok=True)
        output_rel = f"cases/{spec.case_alias}/output.png"
        (case_dir / "output.png").write_bytes(output_bytes)
        ordered_refs = sorted(refs, key=lambda item: item.slot_id)
        ref_entries: list[dict[str, str]] = []
        for ref in ordered_refs:
            suffix = _ref_suffix(spec, ref.slot_id)
            rel = f"cases/{spec.case_alias}/refs/{ref.slot_id}{suffix}"
            (out_root / rel).write_bytes(ref.ref_bytes)
            ref_entries.append(
                {
                    "slot_id": ref.slot_id,
                    "furniture_name": ref.furniture_name,
                    "delivery_kind": ref.delivery_kind,
                    "ref_image": rel,
                }
            )
        case = FidelityCase(
            case_alias=spec.case_alias,
            output_bytes=output_bytes,
            refs=tuple(ordered_refs),
        )
        hashes[spec.case_alias] = case_content_hash(case)
        manifest_cases.append(
            {
                "case_alias": spec.case_alias,
                "output_image": output_rel,
                "refs": ref_entries,
            }
        )
    sheet_manifest = {"cases": manifest_cases}
    (out_root / SHEET_MANIFEST_NAME).write_text(
        json.dumps(sheet_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out_root / "run.json").write_text(
        json.dumps(
            {
                "schema_version": "appearance-fidelity-eval-run-v1",
                "stages": ["derive", "compile", "render"],
                "case_hashes": hashes,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return FidelityEvalResult(sheet_manifest=sheet_manifest, case_hashes=hashes)


def _parse_ref_specs(raw: object) -> tuple[EvalRefSpec, ...]:
    if not isinstance(raw, list) or not raw:
        raise FidelityEvalError("评测 case 缺少 appearance_ref")
    refs: list[EvalRefSpec] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            raise FidelityEvalError("appearance_ref 条目无效")
        slot_id = str(item.get("slot_id") or "").strip()
        name = str(item.get("furniture_name") or "").strip()
        kind = str(item.get("delivery_kind") or "").strip()
        image = str(item.get("ref_image") or "").strip()
        if not slot_id or not name or not kind or not image:
            raise FidelityEvalError("appearance_ref 字段不完整")
        if slot_id in seen:
            raise FidelityEvalError(f"重复 slot_id: {slot_id}")
        seen.add(slot_id)
        refs.append(
            EvalRefSpec(
                slot_id=slot_id,
                furniture_name=name,
                delivery_kind=kind,
                ref_image=image,
            )
        )
    return tuple(refs)


def _assert_catalog_desensitized(document: dict) -> None:
    stack: list[object] = [document]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                if key in _FORBIDDEN_CATALOG_KEYS:
                    raise FidelityEvalError(f"catalog carries identity field: {key}")
                stack.append(value)
        elif isinstance(node, list):
            stack.extend(node)


def _ref_suffix(spec: EvalCaseSpec, slot_id: str) -> str:
    for item in spec.refs:
        if item.slot_id == slot_id:
            suffix = Path(item.ref_image).suffix
            return suffix if suffix else ".webp"
    return ".webp"


def _placeholder_png(alias: str) -> bytes:
    digest = hashlib.sha256(alias.encode("utf-8")).digest()
    image = Image.new("RGB", (32, 32), (digest[0], digest[1], digest[2]))
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()
