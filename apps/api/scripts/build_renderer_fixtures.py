#!/usr/bin/env python3
"""Generate RENDER-001 SpikeScenePackage fixtures under eval/renderer-fixtures/."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.session import SessionLocal  # noqa: E402
from scripts.renderer_spike.package_builder import build_all_fixtures  # noqa: E402
from scripts.run_quality_001_blender_acceptance import (  # noqa: E402
    ALL_FIXTURES,
    build_fixture_package,
)

FINGERPRINT_PATHS = (
    "apps/api/scripts/build_renderer_fixtures.py",
    "apps/api/scripts/run_renderer_spike.py",
    "apps/api/scripts/renderer_spike",
    "packages/renderer-spike-three",
    "docs/superpowers/plans/2026-07-19-task-render-001-deterministic-renderer-spike-implementation-plan.md",
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _git_output(args: list[str]) -> bytes:
    return subprocess.check_output(["git", *args], cwd=_repo_root())


def _tracked_change_bytes() -> bytes:
    parts = [
        _git_output(["diff", "--binary", "--", *FINGERPRINT_PATHS]),
        _git_output(["diff", "--cached", "--binary", "--", *FINGERPRINT_PATHS]),
    ]
    return b"\n".join(parts)


def _untracked_change_bytes() -> bytes:
    raw = _git_output(
        ["status", "--porcelain=v1", "-z", "--", *FINGERPRINT_PATHS],
    )
    parts: list[bytes] = []
    for entry in raw.split(b"\0"):
        if not entry or not entry.startswith(b"?? "):
            continue
        rel = entry[3:].decode("utf-8", errors="replace")
        path = _repo_root() / rel
        if path.is_dir():
            files = sorted(p for p in path.rglob("*") if p.is_file())
        else:
            files = [path] if path.is_file() else []
        for file_path in files:
            rel_file = str(file_path.relative_to(_repo_root()))
            stat = file_path.stat()
            parts.append(json.dumps({"path": rel_file, "size": stat.st_size}).encode())
            if stat.st_size <= 5_000_000:
                parts.append(hashlib.sha256(file_path.read_bytes()).hexdigest().encode())
            else:
                parts.append(b"large-file-content-not-inlined")
    return b"\n".join(parts)


def _git_commit() -> str:
    try:
        head = _git_output(["rev-parse", "--short", "HEAD"]).decode().strip() or "local"
        fingerprint_payload = b"\n".join(
            [
                _tracked_change_bytes(),
                _untracked_change_bytes(),
            ]
        )
        if not fingerprint_payload.strip():
            return head
        digest = hashlib.sha256(fingerprint_payload).hexdigest()[:16]
        return f"{head}+dirty.{digest}"
    except Exception:
        return "local"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fixtures-root",
        type=Path,
        default=Path("eval/renderer-fixtures"),
    )
    parser.add_argument(
        "--v2-only",
        action="store_true",
        help="仅按现有真实缓存重建 QUALITY-001 package-v2.json。",
    )
    args = parser.parse_args()
    if args.v2_only:
        for fixture_id in ALL_FIXTURES:
            production, _local_inputs = build_fixture_package(
                fixture_id,
                fixtures_root=args.fixtures_root,
            )
            production_path = (
                args.fixtures_root / fixture_id / "package-v2.json"
            )
            production_path.write_text(
                production.stamped_package_json,
                encoding="utf-8",
            )
            print(
                f"built {fixture_id}: "
                f"production_v2={production.package_content_hash[:16]}…"
            )
        return 0
    session = SessionLocal()
    try:
        packages = build_all_fixtures(
            db=session,
            fixtures_root=args.fixtures_root,
            git_commit=_git_commit(),
        )
        for pkg in packages:
            production, _local_inputs = build_fixture_package(
                pkg.fixture_id,
                fixtures_root=args.fixtures_root,
            )
            production_path = (
                args.fixtures_root / pkg.fixture_id / "package-v2.json"
            )
            production_path.write_text(
                production.stamped_package_json,
                encoding="utf-8",
            )
            print(
                f"built {pkg.fixture_id}: package={pkg.package_content_hash[:16]}… "
                f"assets={len(pkg.assets)} instances={len(pkg.instances)} "
                f"production_v2={production.package_content_hash[:16]}…"
            )
        print(f"index -> {args.fixtures_root / 'index.json'}")
        return 0
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
