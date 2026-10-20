---
name: verify-formal-render-attempt-fencing
description: Formally check the render attempt-fencing invariant (no SUCCEEDED attempt after a FAILED/PENDING scene reclaim). Use when changing attempt_fencing, reclaim_expired_scene_leases, _converge_invalid_snapshot_scenes, or _finalize_attempt.
---

# Verify formal: render attempt fencing

## Property (one sentence)

After reclaim or converge preempt moves a scene to **PENDING** or **FAILED**, no **RUNNING** attempt may remain (so a late `_finalize_attempt` cannot still succeed).

## Harm (one sentence)

A leftover RUNNING attempt lets a slow old worker write **SUCCEEDED**, producing the documented FAILED/PENDING scene + SUCCEEDED attempt inconsistency and breaking retry/audit/recovery.

## When to run

Run this check when a change touches any covered file below, or when editing lease reclaim / snapshot converge / attempt finalize logic. If unsure, run it.

## Tool and why

**Explicit-state model checking in Python** (`.cursor/skills/verify-formal-render-attempt-fencing/model/check_fencing.py`), not TLA+/TLC.

- The question is whether **events can happen in a bad order** (reclaim/preempt vs late `_finalize_attempt`).
- TLA+ would be the usual choice, but this environment has no working JRE, and the repo already standardizes on `uv`/Python for API work.
- The state space is tiny (one scene, one attempt, finite leases), so a BFS over every interleaving up to a depth bound is exhaustive for the model and cheap to rerun.
- A **code-sync** AST pass ties the model to the real call sites so removing fencing from product code fails the check.

## How to run

From the repo root:

```sh
python3 .cursor/skills/verify-formal-render-attempt-fencing/model/check_fencing.py
```

Expect exit code `0` and lines `OK: code sync` and `OK: invariant holds…`.

Prove the property can fail (broken model, not product code):

```sh
python3 .cursor/skills/verify-formal-render-attempt-fencing/model/check_fencing.py --demo-broken-model
```

Expect a printed counterexample ending in `VIOLATION` and exit `0` (demo success).

## Covered code (keep in sync)

| Model / check piece | Code |
| --- | --- |
| `interrupt_running_attempts` | `apps/api/app/domains/rendering/attempt_fencing.py` |
| `watchdog_reclaim_with_fencing` | `RenderJobService.reclaim_expired_scene_leases` in `apps/api/app/domains/rendering/service.py` |
| `converge_preempt_fail_with_fencing` | `_converge_invalid_snapshot_scenes` in `apps/api/app/workers/tasks.py` |
| `old_worker_finalize_attempt_succeeded` | `RenderPipeline._finalize_attempt` / `_finalize_attempt_in_transaction` in `apps/api/app/domains/rendering/pipeline.py` (WHERE `status=='RUNNING'`) |

Spec anchor: `docs/design/specs/2026-07-25-render-convergence-invariants.md` §3 (fencing + same-transaction interrupt).

**Sync commit:** `e7494e8e47ace3374a87d7e14a10ff6b19cf3e06` (also printed by the checker as `SYNC_COMMIT`).

Move `SYNC_COMMIT` forward **only after** you re-read the four covered functions and confirm each model step still matches an indivisible step in the code (especially: interrupt in the same transaction as preempt/reclaim; finalize guarded by `RUNNING`).

## Bounds and assumptions

- **Bound:** one scene, one attempt; BFS `--max-depth` default `8` (enough for claim → expire → reclaim/converge → late finalize).
- **Assumes:** reclaim/preempt of an **active** lease is refused (modeled as stutter); old workers only succeed via `WHERE status='RUNNING'`.
- **Assumes:** converge preempt of expired `RENDERING` ends the scene as `FAILED` (invalid-snapshot path); watchdog reclaim resets to `PENDING`.
- **Does not model:** multi-scene jobs, job-level `_advance_path`, Celery redelivery, DB isolation anomalies beyond the atomic step boundary, or claim-token mismatches inside `_finalize_scene_failed`.
- A pass means: the **model** with fencing has no counterexample under the bound, **and** the real call sites still match. It is not a proof of the whole worker.

## Reading a failure

- **Code sync FAIL** with “no longer calls interrupt_running_attempts”: product code dropped fencing — treat as a real bug unless the change intentionally moved fencing and you update the model + sync commit together.
- **Invariant FAIL** with fencing enabled: reachable `PENDING`/`FAILED` with `attempt=RUNNING` — fencing missing or model wrong. Do not weaken the invariant.
- **Counterexample** (no fencing) is a short list of step names:

  1. `claim_scene_start_attempt`
  2. `lease_expires`
  3. `watchdog_reclaim_without_fencing` or `converge_preempt_fail_without_fencing`
  4. `VIOLATION` — `scene=PENDING|FAILED`, `attempt=RUNNING` (late finalize would then succeed)

## Known finding (reported, not closed)

With fencing still enabled, the checker prints a **FINDING**: finalize can run after lease expiry while the scene is still `RENDERING`, writing `SUCCEEDED`, then reclaim/preempt leaves `PENDING`/`FAILED` + `SUCCEEDED` because `interrupt_running_attempts` only updates `RUNNING` rows.

Trace shape: `claim → lease_expires → old_worker_finalize_attempt_succeeded → watchdog_reclaim_with_fencing → FINDING`.

This is out of scope for the verified fencing property above. Do not weaken the model to hide it. Do not change product code unless the user asks. Mention it when handing off.

## Distinguishing bug vs modeling error

- If product tests and the AST still show `interrupt_running_attempts` on both paths and finalize still guards `RUNNING`, but the fenced model fails the **RUNNING** invariant → **modeling error** (wrong atomic grouping). Fix the model.
- If AST sync fails because a call was removed → **real bug** (or intentional redesign). Report it; do not delete the check to go green unless the user asks to change product code.
- The SUCCEEDED-before-reclaim **FINDING** line is expected on current code; it is not a modeling error.

## After intentional redesign

1. Update model steps to match the new indivisible code steps.
2. Re-run the checker (fencing invariant must pass) and `--demo-broken-model` (must still show a violation).
3. Advance `SYNC_COMMIT` in `check_fencing.py` and this skill to the confirming commit.
