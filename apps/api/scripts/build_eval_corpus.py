"""固定评测集语料生成(阶段 B1 / Task B1.7,设计 §6.4/§11)。

程序化生成 ≥100 个合成户型夹具(纯几何,无图片、无身份信息)与脱敏 manifest:

    uv run python scripts/build_eval_corpus.py            # 全量(默认参数即冻结口径)
    uv run python scripts/build_eval_corpus.py --check    # 校验提交产物与生成器一致,不落盘

产物:
- eval/fixtures/generated/<case_id>.json ×108(与既有 cache-* 夹具同形状,提交仓库——
  纯文本合成几何,§6.4「仓库只保存脱敏 manifest、schema、标签和 hash」的几何载体);
- eval/manifests/quality-v2.json(eval-manifest-v1 schema;scene_spec_hash =
  canonical_json_sha256(夹具));
- eval/negatives/manifest.json(Q1/Q2 程序化负样本清单:类别/期望 issue 码/内容 hash);
- eval/negatives/runs/<name>.png(确定性 PIL 字节,git-ignore,不进仓库)。

确定性:同一 --seed 重跑字节级一致(测试钉住);修改生成器参数即换语料,须升 eval_set 名。
真实 generation 跑批在 B1.8(run_eval),本脚本不做任何模型调用。
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import eval_corpus  # noqa: E402
from scripts.eval_lib import assert_fixture_desensitized  # noqa: E402

API_ROOT = Path(__file__).resolve().parents[1]
FIXTURES_DIR = API_ROOT / "eval" / "fixtures" / "generated"
MANIFEST_PATH = API_ROOT / "eval" / "manifests" / "quality-v2.json"
NEGATIVES_DIR = API_ROOT / "eval" / "negatives"
NEGATIVES_RUNS_DIR = NEGATIVES_DIR / "runs"  # git-ignore:PNG 字节不进仓库


def _build_all(seed: int) -> tuple[dict[str, str], dict, list[dict]]:
    """生成全部产物内容(纯内存):{文件名: 夹具文本}、manifest、负样本清单。"""
    cases = eval_corpus.build_corpus(seed=seed)
    if len(cases) < 100:
        raise SystemExit(f"语料不足 100 case(实际 {len(cases)}),检查生成器参数")
    fixtures = {
        f"{case.case_id}.json": eval_corpus.fixture_json_text(case.fixture)
        for case in cases
    }
    for case in cases:
        assert_fixture_desensitized(case.fixture)  # 采集期即断言(§11)
    manifest = eval_corpus.manifest_document(cases)
    negatives = eval_corpus.negatives_manifest_entries()
    return fixtures, manifest, negatives


def _write_outputs(seed: int) -> None:
    fixtures, manifest, negatives = _build_all(seed)

    stale = {p.name for p in FIXTURES_DIR.glob("*.json")} - set(fixtures)
    for name in stale:  # 语料缩编时清掉旧 case,保持目录与生成器一致
        (FIXTURES_DIR / name).unlink()
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    for name, text in sorted(fixtures.items()):
        (FIXTURES_DIR / name).write_text(text, encoding="utf-8")

    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    NEGATIVES_RUNS_DIR.mkdir(parents=True, exist_ok=True)
    for entry in negatives:
        builder = eval_corpus.NEGATIVE_BUILDERS[entry["name"]][2]
        (NEGATIVES_RUNS_DIR / f"{entry['name']}.png").write_bytes(builder())
    NEGATIVES_DIR.mkdir(parents=True, exist_ok=True)
    (NEGATIVES_DIR / "manifest.json").write_text(
        json.dumps(
            {
                "eval_set": manifest["eval_set"],
                "note": "Q1/Q2 程序化确定性负样本;PNG 字节在 git-ignore 的 runs/ 子目录,"
                "仓库只存本清单与内容 hash(§6.4)。重建:uv run python "
                "scripts/build_eval_corpus.py。",
                "negatives": negatives,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    splits = [case["split"] for case in manifest["cases"]]
    manifest_rel = MANIFEST_PATH.relative_to(API_ROOT)
    print(
        f"[eval-corpus] {len(fixtures)} fixtures + manifest -> {manifest_rel} "
        f"(calibration={splits.count('calibration')}, holdout={splits.count('holdout')}); "
        f"negatives: {len(negatives)} -> eval/negatives/"
    )


def _check_outputs(seed: int) -> None:
    """提交产物与生成器输出逐字节比对(CI 口径:改了生成器必须重跑并提交)。"""
    fixtures, manifest, negatives = _build_all(seed)
    problems: list[str] = []
    on_disk = {p.name for p in FIXTURES_DIR.glob("*.json")}
    if on_disk != set(fixtures):
        problems.append(
            f"夹具集合不一致:仅盘上 {sorted(on_disk - set(fixtures))[:3]} / "
            f"仅生成器 {sorted(set(fixtures) - on_disk)[:3]}"
        )
    for name, text in fixtures.items():
        path = FIXTURES_DIR / name
        if path.exists() and path.read_text(encoding="utf-8") != text:
            problems.append(f"夹具内容漂移: {name}")
    if MANIFEST_PATH.exists():
        disk_manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        if disk_manifest != manifest:
            problems.append("manifest 与生成器输出不一致")
    else:
        problems.append("manifest 不存在")
    negatives_path = NEGATIVES_DIR / "manifest.json"
    if negatives_path.exists():
        disk_negatives = json.loads(negatives_path.read_text(encoding="utf-8"))
        if disk_negatives.get("negatives") != negatives:
            problems.append("负样本清单与生成器输出不一致")
    else:
        problems.append("负样本清单不存在")

    if problems:
        for problem in problems:
            print(f"[eval-corpus] drift: {problem}", file=sys.stderr)
        raise SystemExit("语料产物与生成器漂移——重跑 uv run python scripts/build_eval_corpus.py")
    print(f"[eval-corpus] check OK: {len(fixtures)} fixtures 与生成器一致")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the frozen eval corpus (B1.7)")
    parser.add_argument(
        "--seed", type=int, default=eval_corpus.DEFAULT_SEED,
        help="生成种子(默认即冻结口径;改种子=换语料,须升 eval_set 名)",
    )
    parser.add_argument(
        "--check", action="store_true", help="只校验提交产物与生成器一致,不落盘"
    )
    args = parser.parse_args()
    if args.check:
        if args.seed != eval_corpus.DEFAULT_SEED:
            parser.error(
                "--check 只对冻结口径(默认 --seed)有意义;非默认 seed 的产物"
                "不是提交产物,无从比对"
            )
        _check_outputs(args.seed)
    else:
        _write_outputs(args.seed)


if __name__ == "__main__":
    main()
