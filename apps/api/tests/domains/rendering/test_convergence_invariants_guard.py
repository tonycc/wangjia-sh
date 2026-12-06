"""Executable guard for render convergence & attempt-fencing invariants.

Replaces manual prose checklists in:
- docs/design/specs/2026-07-25-render-convergence-invariants.md (§1, §3, §5)
- .cursor/skills/verify-formal-render-attempt-fencing/SKILL.md
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

from app.integrations.ai_render.factory import RendererConfigError
from app.workers import tasks

REPO_ROOT = Path(__file__).resolve().parents[5]
APP_ROOT = REPO_ROOT / "apps/api/app"
FENCING_SCRIPT = REPO_ROOT / "scripts/check_attempt_fencing.py"

# Explicit allowlist of production modules allowed to call build_ai_renderer_from_model.
# Any new caller must explicitly handle RendererConfigError and register here.
_ALLOWED_FACTORY_CALLERS = {
    "apps/api/app/domains/ai_models/service.py",
    "apps/api/app/workers/tasks.py",
}


def test_formal_attempt_fencing_model_and_code_sync() -> None:
    """Formal BFS model check + AST call-site sync must pass."""
    result = subprocess.run(
        [sys.executable, str(FENCING_SCRIPT)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (
        f"check_attempt_fencing failed:\n{result.stdout}\n{result.stderr}"
    )
    assert "OK: code sync" in result.stdout
    assert "OK: fencing invariant holds" in result.stdout


def test_worker_deterministic_config_errors_never_swallow_builtin_exceptions() -> None:
    """Worker convergence must only catch RendererConfigError, never RuntimeError/ValueError."""
    assert tasks._DETERMINISTIC_RENDERER_CONFIG_ERRORS == (RendererConfigError,)
    assert RuntimeError not in tasks._DETERMINISTIC_RENDERER_CONFIG_ERRORS
    assert ValueError not in tasks._DETERMINISTIC_RENDERER_CONFIG_ERRORS


def test_renderer_factory_callers_are_explicitly_governed() -> None:
    """Every production caller of build_ai_renderer_from_model must handle RendererConfigError."""
    callers: set[str] = set()
    for py_file in APP_ROOT.rglob("*.py"):
        rel = py_file.relative_to(REPO_ROOT).as_posix()
        if rel == "apps/api/app/integrations/ai_render/factory.py":
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = (
                    func.id
                    if isinstance(func, ast.Name)
                    else func.attr
                    if isinstance(func, ast.Attribute)
                    else None
                )
                if name == "build_ai_renderer_from_model":
                    callers.add(rel)

    assert callers == _ALLOWED_FACTORY_CALLERS, (
        f"Unexpected build_ai_renderer_from_model callers: {sorted(callers)}. "
        "Ensure new callers explicitly catch RendererConfigError and update the guard."
    )
