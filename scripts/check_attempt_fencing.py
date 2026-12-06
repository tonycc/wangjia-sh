#!/usr/bin/env python3
"""Explicit-state model check: render attempt fencing after scene ownership change.

Property (plain): after reclaim/preempt moves a scene to PENDING or FAILED,
no RUNNING attempt may remain (else late _finalize_attempt can still succeed).

Maps to:
  apps/api/app/domains/rendering/attempt_fencing.py::interrupt_running_attempts
  apps/api/app/domains/rendering/service.py::RenderJobService.reclaim_expired_scene_leases
  apps/api/app/workers/tasks.py::_converge_invalid_snapshot_scenes
  apps/api/app/domains/rendering/pipeline.py::RenderPipeline._finalize_attempt
  docs/design/specs/2026-07-25-render-convergence-invariants.md §3

One scene, one attempt, finite actions — every interleaving up to a step bound.
"""

from __future__ import annotations

import argparse
import ast
import sys
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
ATTEMPT_FENCING = REPO_ROOT / "apps/api/app/domains/rendering/attempt_fencing.py"
SERVICE_PY = REPO_ROOT / "apps/api/app/domains/rendering/service.py"
TASKS_PY = REPO_ROOT / "apps/api/app/workers/tasks.py"
PIPELINE_PY = REPO_ROOT / "apps/api/app/domains/rendering/pipeline.py"

# Last commit at which this model was confirmed to describe those files.
# Move forward only after re-reading the covered functions and confirming the
# model steps still match (see SKILL.md).
SYNC_COMMIT = "e7494e8e47ace3374a87d7e14a10ff6b19cf3e06"

COVERAGE = {
    "attempt_fencing.interrupt_running_attempts": ATTEMPT_FENCING,
    "RenderJobService.reclaim_expired_scene_leases": SERVICE_PY,
    "_converge_invalid_snapshot_scenes": TASKS_PY,
    "RenderPipeline._finalize_attempt": PIPELINE_PY,
}


class Scene(str, Enum):
    PENDING = "PENDING"
    RENDERING = "RENDERING"
    FAILED = "FAILED"
    SUCCEEDED = "SUCCEEDED"


class Lease(str, Enum):
    NONE = "none"
    ACTIVE = "active"
    EXPIRED = "expired"


class Attempt(str, Enum):
    NONE = "none"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    INTERRUPTED = "INTERRUPTED"
    FAILED = "FAILED"


@dataclass(frozen=True)
class State:
    scene: Scene
    lease: Lease
    attempt: Attempt


def invariant_holds(state: State) -> bool:
    """Fencing guarantee: ownership change must not leave a RUNNING attempt.

    After watchdog reclaim (→ PENDING) or converge preempt (→ FAILED), a
    RUNNING attempt would let ``_finalize_attempt`` (WHERE status='RUNNING')
    still succeed — the documented FAILED/PENDING scene + SUCCEEDED attempt
    bug. Correct ``interrupt_running_attempts`` makes this invariant hold.

    Note: SUCCEEDED written *before* reclaim (lease expired, scene still
    RENDERING) is a separate race; see ``finding_succeeded_after_late_reclaim``.
    """
    if state.scene in {Scene.FAILED, Scene.PENDING} and state.attempt == Attempt.RUNNING:
        return False
    return True


def finding_succeeded_on_reclaimed_scene(state: State) -> bool:
    """Open finding: SUCCEEDED attempt with PENDING/FAILED scene.

    Reachable if the old worker finalizes after lease expiry but *before*
    reclaim/preempt. interrupt_running_attempts only touches RUNNING rows, so
    a pre-reclaim SUCCEEDED attempt survives. Not closed by current fencing.
    """
    return state.scene in {Scene.FAILED, Scene.PENDING} and state.attempt == Attempt.SUCCEEDED


def successors(state: State, *, fencing: bool) -> list[tuple[str, State]]:
    """Atomic steps named after the code they stand for."""
    out: list[tuple[str, State]] = []

    # Claim PENDING → RENDERING with a new RUNNING attempt (worker _claim_scene).
    if state.scene == Scene.PENDING and state.attempt in {Attempt.NONE, Attempt.INTERRUPTED}:
        out.append(
            (
                "claim_scene_start_attempt",
                State(Scene.RENDERING, Lease.ACTIVE, Attempt.RUNNING),
            )
        )

    # Lease ages out while still RENDERING (worker crash / lost heartbeat).
    if state.scene == Scene.RENDERING and state.lease == Lease.ACTIVE:
        out.append(
            (
                "lease_expires",
                State(state.scene, Lease.EXPIRED, state.attempt),
            )
        )

    # Watchdog reclaim_expired_scene_leases: RENDERING+expired → PENDING.
    # Correct code calls interrupt_running_attempts in the same step.
    if state.scene == Scene.RENDERING and state.lease == Lease.EXPIRED:
        if fencing:
            next_attempt = (
                Attempt.INTERRUPTED if state.attempt == Attempt.RUNNING else state.attempt
            )
            out.append(
                (
                    "watchdog_reclaim_with_fencing",
                    State(Scene.PENDING, Lease.NONE, next_attempt),
                )
            )
        else:
            out.append(
                (
                    "watchdog_reclaim_without_fencing",
                    State(Scene.PENDING, Lease.NONE, state.attempt),
                )
            )

    # Converge preempt of expired RENDERING then finalize FAILED
    # (_converge_invalid_snapshot_scenes preempt + interrupt + _finalize_scene_failed).
    if state.scene == Scene.RENDERING and state.lease == Lease.EXPIRED:
        if fencing:
            next_attempt = (
                Attempt.INTERRUPTED if state.attempt == Attempt.RUNNING else state.attempt
            )
            out.append(
                (
                    "converge_preempt_fail_with_fencing",
                    State(Scene.FAILED, Lease.NONE, next_attempt),
                )
            )
        else:
            out.append(
                (
                    "converge_preempt_fail_without_fencing",
                    State(Scene.FAILED, Lease.NONE, state.attempt),
                )
            )

    # Active lease must not be reclaimed (fencing refuse path).
    if state.scene == Scene.RENDERING and state.lease == Lease.ACTIVE:
        out.append(("refuse_reclaim_active_lease", state))

    # Old worker returns: _finalize_attempt WHERE status='RUNNING' → SUCCEEDED.
    if state.attempt == Attempt.RUNNING:
        out.append(
            (
                "old_worker_finalize_attempt_succeeded",
                State(state.scene, state.lease, Attempt.SUCCEEDED),
            )
        )

    # Happy path: still-owning worker finishes scene + attempt together.
    if (
        state.scene == Scene.RENDERING
        and state.lease == Lease.ACTIVE
        and state.attempt == Attempt.RUNNING
    ):
        out.append(
            (
                "owner_finalize_scene_and_attempt_succeeded",
                State(Scene.SUCCEEDED, Lease.NONE, Attempt.SUCCEEDED),
            )
        )

    return out


def explore(
    *, fencing: bool, max_depth: int
) -> tuple[int, list[str] | None, list[str] | None]:
    """BFS. Return (state_count, fencing_cex|None, succeeded_finding_trace|None)."""
    initial = State(Scene.PENDING, Lease.NONE, Attempt.NONE)
    queue: list[tuple[State, list[str]]] = [(initial, [])]
    seen: set[State] = {initial}
    fencing_cex: list[str] | None = None
    succeeded_finding: list[str] | None = None
    while queue:
        state, trace = queue.pop(0)
        if fencing_cex is None and not invariant_holds(state):
            fencing_cex = trace + [f"VIOLATION {state}"]
        if succeeded_finding is None and finding_succeeded_on_reclaimed_scene(state):
            succeeded_finding = trace + [f"FINDING {state}"]
        if len(trace) >= max_depth:
            continue
        for name, nxt in successors(state, fencing=fencing):
            if name == "refuse_reclaim_active_lease":
                continue
            if nxt not in seen:
                seen.add(nxt)
                queue.append((nxt, trace + [name]))
    return len(seen), fencing_cex, succeeded_finding


def _fn_body_calls(tree: ast.AST, qualname_tail: str, callee: str) -> bool:
    """True if a FunctionDef whose name equals qualname_tail contains a Call to callee."""
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == qualname_tail:
            for child in ast.walk(node):
                if isinstance(child, ast.Call):
                    func = child.func
                    if isinstance(func, ast.Name) and func.id == callee:
                        return True
                    if isinstance(func, ast.Attribute) and func.attr == callee:
                        return True
    return False


def _finalize_attempt_guards_running(tree: ast.AST) -> bool:
    """_finalize_attempt_in_transaction must filter status == 'RUNNING'."""
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_finalize_attempt_in_transaction":
            src = ast.unparse(node)
            return "status == \"RUNNING\"" in src or "status == 'RUNNING'" in src
    return False


def check_code_sync() -> list[str]:
    """Fail if covered call sites no longer match the model's assumptions."""
    errors: list[str] = []
    for label, path in COVERAGE.items():
        if not path.is_file():
            errors.append(f"missing covered file for {label}: {path}")

    fencing_src = ATTEMPT_FENCING.read_text(encoding="utf-8")
    if "def interrupt_running_attempts" not in fencing_src:
        errors.append("attempt_fencing.py no longer defines interrupt_running_attempts")

    service_tree = ast.parse(SERVICE_PY.read_text(encoding="utf-8"))
    if not _fn_body_calls(service_tree, "reclaim_expired_scene_leases", "interrupt_running_attempts"):
        errors.append(
            "reclaim_expired_scene_leases no longer calls interrupt_running_attempts "
            "(watchdog reclaim lost attempt fencing)"
        )

    tasks_tree = ast.parse(TASKS_PY.read_text(encoding="utf-8"))
    if not _fn_body_calls(tasks_tree, "_converge_invalid_snapshot_scenes", "interrupt_running_attempts"):
        errors.append(
            "_converge_invalid_snapshot_scenes no longer calls interrupt_running_attempts "
            "(converge preempt lost attempt fencing)"
        )

    # Order check in converge: interrupt must appear in source before the commit that
    # follows a successful preempt (same-transaction fencing).
    tasks_src = TASKS_PY.read_text(encoding="utf-8")
    fn_start = tasks_src.find("def _converge_invalid_snapshot_scenes")
    if fn_start < 0:
        errors.append("_converge_invalid_snapshot_scenes definition missing")
    else:
        # Rough slice until next top-level def at column 0 after this one.
        rest = tasks_src[fn_start + 1 :]
        next_def = rest.find("\ndef ")
        body = tasks_src[fn_start : fn_start + 1 + next_def if next_def > 0 else fn_start + 8000]
        # Within preempt success path: interrupt_running_attempts then commit.
        marker = "if preempted.rowcount == 1:"
        idx = body.find(marker)
        if idx < 0:
            errors.append("converge preempt rowcount==1 block missing — model out of sync")
        else:
            window = body[idx : idx + 500]
            i_interrupt = window.find("interrupt_running_attempts")
            # commit after the if block is still in the function; require interrupt in window
            if i_interrupt < 0:
                errors.append(
                    "preempted.rowcount==1 block does not call interrupt_running_attempts "
                    "before continuing (atomic fencing broken or moved)"
                )

    pipe_tree = ast.parse(PIPELINE_PY.read_text(encoding="utf-8"))
    if not _finalize_attempt_guards_running(pipe_tree):
        errors.append(
            "_finalize_attempt_in_transaction no longer guards WHERE status==RUNNING "
            "(old-worker fencing close broken)"
        )

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--max-depth",
        type=int,
        default=8,
        help="max action depth for BFS (default 8 covers claim→expire→reclaim/converge→finalize)",
    )
    parser.add_argument(
        "--demo-broken-model",
        action="store_true",
        help="explore the no-fencing model; expect a counterexample (proves the property can fail)",
    )
    parser.add_argument(
        "--skip-code-sync",
        action="store_true",
        help="only run the abstract model (not for normal verification)",
    )
    args = parser.parse_args(argv)

    print(f"sync_commit={SYNC_COMMIT}")
    print("coverage:")
    for label, path in COVERAGE.items():
        print(f"  - {label}: {path.relative_to(REPO_ROOT)}")

    if args.demo_broken_model:
        n, cex, _ = explore(fencing=False, max_depth=args.max_depth)
        print(f"broken_model_states={n}")
        if cex is None:
            print("FAIL: broken model did not violate the invariant — property is vacuous")
            return 1
        print("counterexample (no fencing):")
        for step in cex:
            print(f"  - {step}")
        print("OK: property fails without fencing (as required)")
        return 0

    if not args.skip_code_sync:
        sync_errors = check_code_sync()
        if sync_errors:
            print("FAIL: code sync")
            for err in sync_errors:
                print(f"  - {err}")
            return 1
        print("OK: code sync (call sites + RUNNING guard)")

    n, cex, finding = explore(fencing=True, max_depth=args.max_depth)
    print(f"model_states={n} max_depth={args.max_depth}")
    if cex is not None:
        print("FAIL: fencing invariant violated (¬(scene∈{PENDING,FAILED} ∧ attempt=RUNNING))")
        for step in cex:
            print(f"  - {step}")
        return 1
    print(
        "OK: fencing invariant holds for all interleavings "
        "(¬(scene∈{PENDING,FAILED} ∧ attempt=RUNNING))"
    )
    if finding is not None:
        # Finding stays a finding: do not weaken the model. Exit 0 on the
        # verified fencing property, but print the open race clearly.
        print(
            "FINDING (not closed by current fencing): SUCCEEDED attempt can "
            "coexist with PENDING/FAILED if finalize runs after lease expiry "
            "but before reclaim/preempt:"
        )
        for step in finding:
            print(f"  - {step}")
        print(
            "report_only=1  # product code unchanged; see SKILL.md Known finding"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
