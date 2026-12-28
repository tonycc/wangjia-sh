import subprocess
import sys


def test_celery_loader_registers_project_tasks() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
from app.workers.celery_app import celery_app

celery_app.loader.import_default_modules()
required_tasks = {
    "app.workers.tasks.process_render_job",
    "app.workers.tasks.expire_stale_render_jobs",
    "design_asset.derive",
    "design_asset.dispatch_derivations",
    "quantity.export",
}
missing_tasks = required_tasks.difference(celery_app.tasks)
if missing_tasks:
    raise SystemExit(f"missing Celery tasks: {sorted(missing_tasks)}")

derivation_task = celery_app.tasks["design_asset.derive"]
if getattr(derivation_task, "queue", None) != "model-derivation":
    raise SystemExit(f"derivation task queue mismatch: {derivation_task.queue!r}")
if not getattr(derivation_task, "acks_late", False):
    raise SystemExit("derivation task must use acks_late=True")
if not getattr(derivation_task, "reject_on_worker_lost", False):
    raise SystemExit("derivation task must reject on worker lost")
""",
        ],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0, result.stderr
