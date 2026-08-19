"""M4-5 商品保真跑批 runner：派生→编译→渲染三阶段编排与 sheet manifest。"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from PIL import Image

from scripts.appearance_fidelity import (
    FakeFidelityStages,
    FidelityEvalError,
    parse_eval_catalog,
    run_fidelity_eval,
)
from scripts.build_appearance_fidelity_sheet import main as build_sheet_main
from scripts.run_appearance_fidelity_eval import main as run_eval_main


def _png(color: tuple[int, int, int], size=(32, 32)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def _webp(color: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color).save(buf, format="WEBP")
    return buf.getvalue()


def _write_catalog(root: Path) -> Path:
    (root / "sources").mkdir()
    (root / "derived" / "sofa").mkdir(parents=True)
    (root / "derived" / "table").mkdir(parents=True)
    (root / "sources" / "sofa.fbx").write_bytes(b"Kaydara FBX Binary  \x00")
    (root / "sources" / "table.fbx").write_bytes(b"Kaydara FBX Binary  \x00")
    (root / "derived" / "sofa" / "front.webp").write_bytes(_webp((200, 30, 30)))
    (root / "derived" / "table" / "front.webp").write_bytes(_webp((30, 180, 30)))
    catalog = {
        "schema_version": "appearance-fidelity-eval-v1",
        "cases": [
            {
                "case_alias": "gen-fam02-bedroom",
                "source_model": "sources/table.fbx",
                "refs": [
                    {
                        "slot_id": "s2",
                        "furniture_name": "茶几",
                        "delivery_kind": "contact_sheet",
                        "ref_image": "derived/table/front.webp",
                    }
                ],
            },
            {
                "case_alias": "gen-fam01-living",
                "source_model": "sources/sofa.fbx",
                "refs": [
                    {
                        "slot_id": "s1",
                        "furniture_name": "沙发",
                        "delivery_kind": "primary",
                        "ref_image": "derived/sofa/front.webp",
                    }
                ],
            },
        ],
    }
    path = root / "catalog.json"
    path.write_text(json.dumps(catalog), encoding="utf-8")
    return path


def test_parse_eval_catalog_sorts_by_alias_and_rejects_identity(tmp_path: Path) -> None:
    catalog_path = _write_catalog(tmp_path)
    specs = parse_eval_catalog(
        json.loads(catalog_path.read_text(encoding="utf-8")),
        root=tmp_path,
    )
    assert [item.case_alias for item in specs] == [
        "gen-fam01-living",
        "gen-fam02-bedroom",
    ]

    dirty = json.loads(catalog_path.read_text(encoding="utf-8"))
    dirty["community_name"] = "某小区"
    with pytest.raises(FidelityEvalError, match="identity"):
        parse_eval_catalog(dirty, root=tmp_path)


def test_run_fidelity_eval_calls_derive_compile_render_in_order(tmp_path: Path) -> None:
    _write_catalog(tmp_path)
    specs = parse_eval_catalog(
        json.loads((tmp_path / "catalog.json").read_text(encoding="utf-8")),
        root=tmp_path,
    )
    stages = FakeFidelityStages(
        root=tmp_path,
        outputs={
            "gen-fam01-living": _png((10, 10, 10)),
            "gen-fam02-bedroom": _png((20, 20, 20)),
        },
    )
    out = tmp_path / "out"
    result = run_fidelity_eval(specs, stages=stages, out_root=out)

    assert stages.calls == [
        "derive:gen-fam01-living",
        "compile:gen-fam01-living",
        "render:gen-fam01-living",
        "derive:gen-fam02-bedroom",
        "compile:gen-fam02-bedroom",
        "render:gen-fam02-bedroom",
    ]
    aliases = [case["case_alias"] for case in result.sheet_manifest["cases"]]
    assert aliases == ["gen-fam01-living", "gen-fam02-bedroom"]
    living = result.sheet_manifest["cases"][0]
    assert living["output_image"] == "cases/gen-fam01-living/output.png"
    assert living["refs"][0]["ref_image"] == "cases/gen-fam01-living/refs/s1.webp"
    assert (out / living["output_image"]).is_file()
    assert (out / living["refs"][0]["ref_image"]).is_file()
    assert (out / "sheet_manifest.json").is_file()


def test_run_fidelity_eval_fail_closed_when_ref_missing(tmp_path: Path) -> None:
    catalog_path = _write_catalog(tmp_path)
    (tmp_path / "derived" / "sofa" / "front.webp").unlink()
    specs = parse_eval_catalog(
        json.loads(catalog_path.read_text(encoding="utf-8")),
        root=tmp_path,
    )
    with pytest.raises(FidelityEvalError, match="appearance_ref"):
        run_fidelity_eval(
            specs,
            stages=FakeFidelityStages(root=tmp_path),
            out_root=tmp_path / "out",
        )


def test_cli_writes_manifest_consumed_by_sheet(tmp_path: Path) -> None:
    catalog = _write_catalog(tmp_path)
    out = tmp_path / "run"
    assert (
        run_eval_main(
            [
                "--catalog",
                str(catalog),
                "--root",
                str(tmp_path),
                "--out",
                str(out),
                "--stages",
                "fake",
            ]
        )
        == 0
    )
    sheets = tmp_path / "sheets"
    csv_path = tmp_path / "review.csv"
    assert (
        build_sheet_main(
            [
                "--manifest",
                str(out / "sheet_manifest.json"),
                "--root",
                str(out),
                "--sheets-out",
                str(sheets),
                "--csv-out",
                str(csv_path),
            ]
        )
        == 0
    )
    assert (sheets / "gen-fam01-living.png").is_file()
    assert (sheets / "gen-fam02-bedroom.png").is_file()
    rows = csv_path.read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("case_alias")
    assert any("gen-fam01-living" in line and "s1" in line for line in rows)
    assert any("gen-fam02-bedroom" in line and "s2" in line for line in rows)
