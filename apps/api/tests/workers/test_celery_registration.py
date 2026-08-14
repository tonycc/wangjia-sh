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
    "app.workers.quality_tasks.process_quality_evaluation",
    "design_asset.derive",
    "design_asset.dispatch_derivations",
    "quantity.export",
}
missing_tasks = required_tasks.difference(celery_app.tasks)
if missing_tasks:
    raise SystemExit(f"missing Celery tasks: {sorted(missing_tasks)}")

quality_task = celery_app.tasks["app.workers.quality_tasks.process_quality_evaluation"]
if getattr(quality_task, "queue", None) != "quality":
    raise SystemExit(f"quality task not bound to quality queue: {quality_task.queue!r}")
# P1-3:worker 收到消息后崩溃的兜底是 acks_late 重投(quality 无域内
# lease/watchdog,任务幂等可安全重投)——静默回退会丢掉该兜底。
if not getattr(quality_task, "acks_late", False):
    raise SystemExit("quality task must run with acks_late=True (P1-3)")
if not getattr(quality_task, "reject_on_worker_lost", False):
    raise SystemExit("quality task must reject on worker lost (P1-3)")
if getattr(quality_task, "max_retries", None) != 10:
    raise SystemExit("quality task must use max_retries=10 (P1-3)")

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
