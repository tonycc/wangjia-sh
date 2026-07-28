"""生成 holdout 前的阶段 C calibration 双人批准 freeze。"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

SUMMARY_SCHEMA = "stage-c-recovery-calibration-summary-v2"
FREEZE_SCHEMA = "stage-c-recovery-calibration-freeze-v1"
PROFILE_SCHEMA = "d6c-controlled-admission-profile-v1"
EVAL_SET = "stage-c-recovery-execute-v1"
READY_FOR_HOLDOUT = "READY_FOR_HOLDOUT"
CONFIG_HASH_FIELDS = {
    "quality_admission_record_hash": "quality_admission_record_hash",
    "quality_policy_hash": "quality_policy_hash",
    "quality_model_config_hash": "quality_model_config_hash",
    "primary_model_config_hash": "primary_model_config_hash",
    "repair_model_config_hash": "repair_model_config_hash",
    "backup_model_config_hash": "backup_model_config_hash",
    "recovery_policy_hash": "policy_hash",
}


class StageCCalibrationFreezeError(ValueError):
    """calibration freeze 输入或批准信息无效。"""


def sha256_file(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as exc:
        raise StageCCalibrationFreezeError(f"冻结文件无法读取: {path}") from exc


def canonical_json_sha256(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def _read_json(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise StageCCalibrationFreezeError(f"{label} 无法读取: {path}") from exc
    if not isinstance(value, dict):
        raise StageCCalibrationFreezeError(f"{label} 必须是 JSON object")
    return value


def _verify_hash(path: Path, expected: str, label: str) -> str:
    _require_sha256(expected, f"expected {label}")
    actual = sha256_file(path)
    if actual != expected:
        raise StageCCalibrationFreezeError(
            f"{label} hash 漂移: expected={expected} actual={actual}"
        )
    return actual


def _require_sha256(value: object, label: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise StageCCalibrationFreezeError(f"{label} SHA-256 无效")
    return value


def _valid_alias(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value[0].isalnum()
        and all(
            character.isascii() and (character.isalnum() or character in "_-")
            for character in value
        )
    )


def _validate_approved_at(value: str) -> None:
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise StageCCalibrationFreezeError(
            "approved_at 必须是 UTC 秒级时间"
        ) from None


def _config_hashes(snapshot: dict[str, Any]) -> dict[str, str | None]:
    recovery = snapshot.get("recovery")
    if not isinstance(recovery, dict):
        raise StageCCalibrationFreezeError("renderer snapshot 缺少 recovery")
    hashes = {
        freeze_name: recovery.get(snapshot_name)
        for freeze_name, snapshot_name in CONFIG_HASH_FIELDS.items()
    }
    for name, value in hashes.items():
        if name == "backup_model_config_hash" and value is None:
            continue
        _require_sha256(value, name)
    return hashes


def build_calibration_freeze(
    *,
    summary: dict[str, Any],
    profile: dict[str, Any],
    renderer_snapshot: dict[str, Any],
    artifact_hashes: dict[str, str],
    approved_by: list[str],
    approved_at: str,
) -> dict[str, Any]:
    if (
        summary.get("schema_version") != SUMMARY_SCHEMA
        or summary.get("eval_set") != EVAL_SET
        or summary.get("split") != "calibration"
        or summary.get("calibration_verdict") != READY_FOR_HOLDOUT
        or not isinstance(summary.get("run_label"), str)
        or not summary["run_label"]
        or summary.get("blockers") != []
    ):
        raise StageCCalibrationFreezeError(
            "calibration summary 未达到 READY_FOR_HOLDOUT"
        )
    if profile.get("schema_version") != PROFILE_SCHEMA:
        raise StageCCalibrationFreezeError("admission profile schema 无效")
    holdout = profile.get("holdout_freeze")
    release = profile.get("release")
    envelope = profile.get("cost_envelope")
    if (
        not isinstance(holdout, dict)
        or holdout.get("required_summary_schema_version") != SUMMARY_SCHEMA
        or holdout.get("required_calibration_verdict") != READY_FOR_HOLDOUT
        or holdout.get("distinct_approver_count") != 2
        or not isinstance(release, dict)
        or release.get("automatic_user_delivery_enabled") is not False
        or not isinstance(envelope, dict)
        or envelope.get("constitutes_external_call_authorization") is not False
    ):
        raise StageCCalibrationFreezeError("admission profile holdout 边界无效")
    if (
        len(approved_by) != 2
        or len(set(approved_by)) != 2
        or not all(_valid_alias(alias) for alias in approved_by)
    ):
        raise StageCCalibrationFreezeError("freeze 必须由两个不同 alias 批准")
    _validate_approved_at(approved_at)

    required_hashes = {
        "summary_sha256",
        "annotations_sha256",
        "reveal_map_sha256",
        "bindings_sha256",
        "manifest_sha256",
        "admission_profile_sha256",
        "renderer_snapshot_file_sha256",
    }
    if set(artifact_hashes) != required_hashes:
        raise StageCCalibrationFreezeError("artifact hash 字段集合无效")
    for name, value in artifact_hashes.items():
        _require_sha256(value, name)

    frozen_inputs = summary.get("frozen_inputs")
    if not isinstance(frozen_inputs, dict):
        raise StageCCalibrationFreezeError("summary 缺少 frozen_inputs")
    for name in (
        "annotations_sha256",
        "reveal_map_sha256",
        "bindings_sha256",
        "manifest_sha256",
        "admission_profile_sha256",
    ):
        if frozen_inputs.get(name) != artifact_hashes[name]:
            raise StageCCalibrationFreezeError(f"summary {name} 与冻结文件不一致")

    return {
        "schema_version": FREEZE_SCHEMA,
        "eval_set": EVAL_SET,
        "calibration_run_label": summary["run_label"],
        "decision": READY_FOR_HOLDOUT,
        "summary_schema_version": SUMMARY_SCHEMA,
        "summary_sha256": artifact_hashes["summary_sha256"],
        "annotations_sha256": artifact_hashes["annotations_sha256"],
        "reveal_map_sha256": artifact_hashes["reveal_map_sha256"],
        "bindings_sha256": artifact_hashes["bindings_sha256"],
        "manifest_sha256": artifact_hashes["manifest_sha256"],
        "renderer_config_snapshot_hash": canonical_json_sha256(renderer_snapshot),
        "config_hashes": _config_hashes(renderer_snapshot),
        "approved_by": approved_by,
        "approved_at": approved_at,
    }


def write_calibration_freeze(
    *,
    summary_path: Path,
    profile_path: Path,
    annotations_path: Path,
    reveal_map_path: Path,
    bindings_path: Path,
    manifest_path: Path,
    renderer_snapshot_path: Path,
    expected_hashes: dict[str, str],
    approved_by: list[str],
    approved_at: str,
    output_path: Path,
) -> dict[str, Any]:
    if output_path.exists():
        raise StageCCalibrationFreezeError(
            f"拒绝覆盖已有 calibration freeze: {output_path}"
        )
    paths = {
        "summary_sha256": summary_path,
        "admission_profile_sha256": profile_path,
        "annotations_sha256": annotations_path,
        "reveal_map_sha256": reveal_map_path,
        "bindings_sha256": bindings_path,
        "manifest_sha256": manifest_path,
        "renderer_snapshot_file_sha256": renderer_snapshot_path,
    }
    if set(expected_hashes) != set(paths):
        raise StageCCalibrationFreezeError("expected hash 字段集合无效")
    artifact_hashes = {
        name: _verify_hash(path, expected_hashes[name], name)
        for name, path in paths.items()
    }
    freeze = build_calibration_freeze(
        summary=_read_json(summary_path, "calibration summary"),
        profile=_read_json(profile_path, "admission profile"),
        renderer_snapshot=_read_json(renderer_snapshot_path, "renderer snapshot"),
        artifact_hashes=artifact_hashes,
        approved_by=approved_by,
        approved_at=approved_at,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(freeze, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return freeze


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--admission-profile", type=Path, required=True)
    parser.add_argument("--annotations", type=Path, required=True)
    parser.add_argument("--reveal-map", type=Path, required=True)
    parser.add_argument("--bindings", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--renderer-snapshot", type=Path, required=True)
    parser.add_argument("--expected-summary-sha256", required=True)
    parser.add_argument("--expected-admission-profile-sha256", required=True)
    parser.add_argument("--expected-annotations-sha256", required=True)
    parser.add_argument("--expected-reveal-map-sha256", required=True)
    parser.add_argument("--expected-bindings-sha256", required=True)
    parser.add_argument("--expected-manifest-sha256", required=True)
    parser.add_argument("--expected-renderer-snapshot-file-sha256", required=True)
    parser.add_argument("--approved-by", nargs=2, required=True)
    parser.add_argument("--approved-at", required=True)
    parser.add_argument("--out", type=Path, required=True)
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    freeze = write_calibration_freeze(
        summary_path=args.summary,
        profile_path=args.admission_profile,
        annotations_path=args.annotations,
        reveal_map_path=args.reveal_map,
        bindings_path=args.bindings,
        manifest_path=args.manifest,
        renderer_snapshot_path=args.renderer_snapshot,
        expected_hashes={
            "summary_sha256": args.expected_summary_sha256,
            "admission_profile_sha256": args.expected_admission_profile_sha256,
            "annotations_sha256": args.expected_annotations_sha256,
            "reveal_map_sha256": args.expected_reveal_map_sha256,
            "bindings_sha256": args.expected_bindings_sha256,
            "manifest_sha256": args.expected_manifest_sha256,
            "renderer_snapshot_file_sha256": (
                args.expected_renderer_snapshot_file_sha256
            ),
        },
        approved_by=args.approved_by,
        approved_at=args.approved_at,
        output_path=args.out,
    )
    print(json.dumps(freeze, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
