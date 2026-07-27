"""执行阶段 C C9-R1 Q3 保守策略离线回放。"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import stage_c_q3_conservative_replay  # noqa: E402


def _load_and_verify(path: Path, expected_sha256: str) -> tuple[dict[str, Any], str]:
    payload = path.read_bytes()
    actual_sha256 = hashlib.sha256(payload).hexdigest()
    if actual_sha256 != expected_sha256:
        raise stage_c_q3_conservative_replay.StageCQ3ReplayError(
            f"audit SHA-256 不匹配: expected={expected_sha256} actual={actual_sha256}"
        )
    try:
        document = json.loads(payload)
    except json.JSONDecodeError as error:
        raise stage_c_q3_conservative_replay.StageCQ3ReplayError(
            f"audit JSON 无效: {error}"
        ) from error
    if not isinstance(document, dict):
        raise stage_c_q3_conservative_replay.StageCQ3ReplayError(
            "audit 根节点必须是对象"
        )
    return document, actual_sha256


def _write_replay(target: Path, replay: dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("x", encoding="utf-8") as handle:
            handle.write(
                json.dumps(replay, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
            )
    except FileExistsError as error:
        raise stage_c_q3_conservative_replay.StageCQ3ReplayError(
            f"拒绝覆盖已有 replay: {target}"
        ) from error


def main() -> None:
    parser = argparse.ArgumentParser(description="阶段 C C9-R1 Q3 保守策略离线回放")
    parser.add_argument("--audit", required=True)
    parser.add_argument("--expected-audit-sha256", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    try:
        audit, audit_sha256 = _load_and_verify(
            Path(args.audit),
            args.expected_audit_sha256,
        )
        replay = stage_c_q3_conservative_replay.replay_calibration(
            audit,
            source_audit_sha256=audit_sha256,
        )
        target = Path(args.out)
        _write_replay(target, replay)
        print(
            "[stage-c-c9-r1] "
            f"outputs={replay['frozen_inputs']['output_count']} "
            f"recommendations={replay['recommendation_counts']} "
            f"verdict={replay['internal_rehearsal_gate']['verdict']} -> {target}"
        )
    except (OSError, stage_c_q3_conservative_replay.StageCQ3ReplayError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
