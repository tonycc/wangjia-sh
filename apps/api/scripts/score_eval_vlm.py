"""VLM 自动打分(OPT3-1):视觉模型对照控制图与产出图,填打分表的观测列。

对一个 run 的每个场景,把控制图 + 产出图 + 期望开口清单发给视觉模型,判定逐开口是否召回、
方位是否正确,以及场景级误生成/比例忠实/美观度。产出 VLM 版打分 CSV,喂 score_eval.py。

**须先校准**:VLM 评判有偏差。先人工手评一小批(scores-openings.csv 填 *_a 列),再对同批
跑本脚本,`--calibrate` 比对一致率;一致率高才可信其余。视觉模型须 OpenAI 兼容(如 dashscope
compat 的 qwen-vl-max、GPT-4o);wan2.7 只能生成不能评判,需另配视觉模型。

    # 打分
    uv run python scripts/score_eval_vlm.py --run runs/L2 \\
        --vlm-endpoint https://dashscope.aliyuncs.com/compatible-mode/v1 \\
        --vlm-model qwen-vl-max --vlm-api-key <key> --out runs/L2

    # 校准(人工已填 *_a 列的 CSV vs VLM 输出)
    uv run python scripts/score_eval_vlm.py --calibrate --human runs/L2/scores-openings.csv \\
        --vlm runs/L2/scores-openings-vlm.csv
"""

import argparse
import base64
import csv
import json
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.eval_lib import (  # noqa: E402
    OPENING_SCORE_COLUMNS,
    SCENE_SCORE_COLUMNS,
    fixture_to_spatial_model,
    load_fixture,
)

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "eval" / "fixtures"
_ORIENTATIONS = {"left", "front", "right", "absent"}


# ---------------------------------------------------------------------------
# 纯函数(可测):场景定位、prompt、解析、填表、一致率
# ---------------------------------------------------------------------------


def room_index_map(alias: str) -> dict[str, int]:
    """room_id → 场景枚举序(与 pipeline 建场景的顺序一致:model.rooms enumerate)。"""
    model = fixture_to_spatial_model(load_fixture(FIXTURES_DIR / f"{alias}.json"))
    return {room.id: index for index, room in enumerate(model.rooms)}


def scene_image_paths(
    run_dir: Path, alias: str, repeat: int, scene_index: int
) -> tuple[Path, Path]:
    scene_id = f"{alias}-r{repeat}-s{scene_index}"
    job = f"{alias}-r{repeat}"
    base = run_dir / "assets" / "render-jobs" / job
    return (
        base / "control-maps" / scene_id / "1.png",
        base / "scenes" / scene_id / "1.png",
    )


def build_judge_prompt(control_style: str, expected: list[dict[str, str]]) -> str:
    marker = (
        "语义分区图(蓝色块=门、绿色块=窗、灰=墙、浅棕=地面)"
        if control_style == "semantic"
        else "线框图(黑色线框标注墙体与门窗矩形)"
    )
    lines = [
        "图1是房间的控制图,为" + marker + ";图2是 AI 按图1生成的写实效果图,机位相同。",
        "请对照两图判定:图2是否在对应位置渲染出了图1标注的门/窗。逐条判断下列期望开口:",
    ]
    for i, opening in enumerate(expected):
        lines.append(
            f"  开口{i}: 类型={opening['kind']} 期望屏幕方位={opening['expected_orientation']}"
            "(left=画面左三分之一, front=中间, right=右三分之一)"
        )
    lines.append(
        "只输出 JSON,不要解释:"
        '{"openings":[{"recalled":0或1,"orientation":"left|front|right|absent"},...按上面开口顺序],'
        '"false_generated":额外多出的门窗数,"fidelity":比例忠实1-5,"aesthetics":美观度1-5}。'
        "recalled=图2该位置附近有对应类型的门/窗则1否则0;orientation=图2中该开口实际所在屏幕方位"
        "(未召回填absent)。"
    )
    return "\n".join(lines)


def parse_judgement(text: str) -> dict[str, Any]:
    """从 VLM 文本中稳健提取 JSON(容忍 markdown 围栏/前后噪声)。"""
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < 0 or end <= start:
        raise ValueError(f"no JSON object in VLM response: {text[:120]!r}")
    data = json.loads(text[start : end + 1])
    openings = data.get("openings", [])
    if not isinstance(openings, list):
        raise ValueError("VLM 'openings' is not a list")
    return {
        "openings": [
            {
                "recalled": 1 if _truthy(o.get("recalled")) else 0,
                "orientation": (
                    str(o.get("orientation", "absent")).strip().lower()
                    if str(o.get("orientation", "")).strip().lower() in _ORIENTATIONS
                    else "absent"
                ),
            }
            for o in openings
        ],
        "false_generated": _int(data.get("false_generated"), 0),
        "fidelity": _int(data.get("fidelity"), 0),
        "aesthetics": _int(data.get("aesthetics"), 0),
    }


def fill_opening_rows(
    scene_opening_rows: list[dict[str, Any]], judged_openings: list[dict[str, Any]]
) -> None:
    """把 VLM 逐开口判定写入观测列(*_final,与 score_eval 汇总口径一致)。"""
    for row, judged in zip(scene_opening_rows, judged_openings, strict=False):
        recalled = judged["recalled"]
        row["recalled_final"] = recalled
        row["orientation_ok_final"] = (
            1 if recalled and judged["orientation"] == row["expected_orientation"] else 0
        )
        # VLM 不可靠给精确坐标,位置误差列留空(score_eval 自动跳过)
        row["observed_norm_x_final"] = ""
        row["observed_norm_y_final"] = ""


def fill_scene_row(scene_row: dict[str, Any], judgement: dict[str, Any]) -> None:
    scene_row["false_generated_final"] = judgement["false_generated"]
    scene_row["fidelity_final"] = judgement["fidelity"]
    scene_row["aesthetics_final"] = judgement["aesthetics"]


def agreement(human_rows: list[dict[str, Any]], vlm_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """校准:人工 *_a 列 与 VLM *_final 列的逐开口一致率。按 (scene,opening_id) 对齐。"""
    vlm_by_key = {
        (r["fixture_alias"], r["room_id"], r["repeat_index"], r["opening_id"]): r
        for r in vlm_rows
    }
    recall_match = orient_match = compared = 0
    for h in human_rows:
        key = (h["fixture_alias"], h["room_id"], h["repeat_index"], h["opening_id"])
        v = vlm_by_key.get(key)
        if v is None or not _present(h.get("recalled_a")):
            continue
        compared += 1
        if str(h.get("recalled_a")).strip() == str(v.get("recalled_final")).strip():
            recall_match += 1
        if str(h.get("orientation_ok_a")).strip() == str(v.get("orientation_ok_final")).strip():
            orient_match += 1
    return {
        "compared": compared,
        "recall_agreement": recall_match / compared if compared else None,
        "orientation_agreement": orient_match / compared if compared else None,
    }


def _truthy(v: Any) -> bool:
    return str(v).strip() in {"1", "true", "True", "yes", "y"}


def _present(v: Any) -> bool:
    return v is not None and str(v).strip() != ""


def _int(v: Any, default: int) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# VLM 调用(OpenAI 兼容 chat.completions + 图像)——需真实 key,单测不覆盖
# ---------------------------------------------------------------------------


def call_vlm(endpoint: str, model: str, api_key: str, prompt: str, images: list[Path]) -> str:
    import httpx

    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for path in images:
        b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        content.append(
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}
        )
    response = httpx.post(
        f"{endpoint.rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={"model": model, "messages": [{"role": "user", "content": content}],
              "temperature": 0},
        timeout=120,
    )
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]


def call_vlm_with_retry(
    args: argparse.Namespace, prompt: str, images: list[Path]
) -> str:
    """节流 + 退避重试(VLM 也有 RPM 限流,避免像渲染臂那样大面积失败被跳过)。"""
    last: Exception | None = None
    for attempt in range(args.retries + 1):
        if args.sleep > 0:
            time.sleep(args.sleep)
        try:
            return call_vlm(args.vlm_endpoint, args.vlm_model, args.vlm_api_key, prompt, images)
        except Exception as error:  # noqa: BLE001 — 退避后重试
            last = error
            if attempt < args.retries:
                time.sleep(5.0 * (2**attempt))
    raise last  # type: ignore[misc]


def _read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({c: row.get(c, "") for c in columns})


def score_run(args: argparse.Namespace) -> None:
    run_dir = Path(args.run)
    run_meta = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    control_style = run_meta.get("control_style", "lineart")
    opening_rows = _read_csv(run_dir / "scores-openings.csv")
    scene_rows = _read_csv(run_dir / "scores-scenes.csv")

    by_scene: dict[tuple, list[dict]] = defaultdict(list)
    for row in opening_rows:
        by_scene[(row["fixture_alias"], row["room_id"], row["repeat_index"])].append(row)
    scene_row_by_key = {
        (r["fixture_alias"], r["room_id"], r["repeat_index"]): r for r in scene_rows
    }
    index_cache: dict[str, dict[str, int]] = {}

    scored = 0
    for (alias, room_id, repeat), rows in by_scene.items():
        index_map = index_cache.setdefault(alias, room_index_map(alias))
        control, render = scene_image_paths(run_dir, alias, int(repeat), index_map[room_id])
        if not (control.exists() and render.exists()):
            print(f"[vlm] 跳过 {alias}/{room_id}(图缺失)")
            continue
        expected = [
            {"kind": r["kind"], "expected_orientation": r["expected_orientation"]} for r in rows
        ]
        prompt = build_judge_prompt(control_style, expected)
        try:
            judgement = parse_judgement(
                call_vlm_with_retry(args, prompt, [control, render])
            )
        except Exception as error:  # noqa: BLE001 — 单场景失败不中断整批
            print(f"[vlm] {alias}/{room_id} 判定失败: {error}")
            continue
        fill_opening_rows(rows, judgement["openings"])
        scene_key = (alias, room_id, repeat)
        if scene_key in scene_row_by_key:
            fill_scene_row(scene_row_by_key[scene_key], judgement)
        scored += 1

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    _write_csv(out / "scores-openings-vlm.csv", OPENING_SCORE_COLUMNS, opening_rows)
    _write_csv(out / "scores-scenes-vlm.csv", SCENE_SCORE_COLUMNS, scene_rows)
    print(f"[vlm] scored {scored} scenes -> {out}/scores-*-vlm.csv")
    print("[vlm] 下一步: score_eval.py 换用 -vlm.csv 汇总;首次务必 --calibrate")


def main() -> None:
    parser = argparse.ArgumentParser(description="VLM auto-scorer for the render eval")
    parser.add_argument("--calibrate", action="store_true", help="比对人工与 VLM 一致率")
    parser.add_argument("--human", help="校准:人工填 *_a 列的 scores-openings.csv")
    parser.add_argument("--vlm", help="校准:VLM 输出的 scores-openings-vlm.csv")
    parser.add_argument("--run", help="打分:run 目录")
    parser.add_argument("--out", help="打分:VLM CSV 输出目录")
    parser.add_argument("--vlm-endpoint", default="https://dashscope.aliyuncs.com/compatible-mode/v1")
    parser.add_argument("--vlm-model", default="qwen-vl-max")
    parser.add_argument("--vlm-api-key", default="")
    parser.add_argument("--sleep", type=float, default=1.0, help="每次 VLM 调用前 pace 秒")
    parser.add_argument("--retries", type=int, default=3, help="VLM 调用失败退避重试次数")
    args = parser.parse_args()

    if args.calibrate:
        if not (args.human and args.vlm):
            parser.error("--calibrate 需 --human 与 --vlm")
        result = agreement(_read_csv(Path(args.human)), _read_csv(Path(args.vlm)))
        print(f"[calibrate] 对齐 {result['compared']} 个开口")
        print(f"  召回一致率: {result['recall_agreement']}")
        print(f"  方位一致率: {result['orientation_agreement']}")
        return

    if not (args.run and args.out and args.vlm_api_key):
        parser.error("打分需 --run/--out/--vlm-api-key")
    score_run(args)


if __name__ == "__main__":
    main()
