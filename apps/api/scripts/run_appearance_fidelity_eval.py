"""商品保真一致率跑批 runner（M4-5 / 阶段 B1，§0.2 结果层）。

对固定样本目录逐 case 执行 派生 → 编译 → 渲染，收集输出图与 appearance_ref，
写出 `sheet_manifest.json` 供 `build_appearance_fidelity_sheet.py` 消费。

`--stages fake`：CI / 无供应商额度。derive 读取目录中已有 appearance_ref 与源文件，
compile 只发回执，render 使用目录中的 output_image 或合成确定性占位 PNG。
真实 Blender 派生与供应商渲染不在本脚本内嵌，需样本与环境就绪后另接。

用法：

    uv run python scripts/run_appearance_fidelity_eval.py \\
        --catalog eval/manifests/appearance-fidelity-catalog.json \\
        --root runs/appearance-fidelity-samples \\
        --out runs/appearance-fidelity
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.appearance_fidelity import (  # noqa: E402
    FakeFidelityStages,
    parse_eval_catalog,
    run_fidelity_eval,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", required=True, help="评测目录 JSON")
    parser.add_argument("--root", required=True, help="目录内路径的相对根")
    parser.add_argument("--out", required=True, help="跑批输出根目录")
    parser.add_argument(
        "--stages",
        choices=("fake",),
        default="fake",
        help="fake=三阶段契约自测；真实派生/供应商不在本脚本内嵌",
    )
    args = parser.parse_args(argv)

    root = Path(args.root)
    catalog = json.loads(Path(args.catalog).read_text(encoding="utf-8"))
    specs = parse_eval_catalog(catalog, root=root)
    result = run_fidelity_eval(
        specs,
        stages=FakeFidelityStages(root=root),
        out_root=Path(args.out),
    )
    print(f"cases: {len(result.sheet_manifest['cases'])} -> {args.out}")
    print(f"sheet manifest: {Path(args.out) / 'sheet_manifest.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
