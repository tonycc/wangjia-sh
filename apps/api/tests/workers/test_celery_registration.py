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
    "quantity.export",
}
missing_tasks = required_tasks.difference(celery_app.tasks)
if missing_tasks:
    raise SystemExit(f"missing Celery tasks: {sorted(missing_tasks)}")

quality_task = celery_app.tasks["app.workers.quality_tasks.process_quality_evaluation"]
if getattr(quality_task, "queue", None) != "quality":
    raise SystemExit(f"quality task not bound to quality queue: {quality_task.queue!r}")
""",
        ],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0, result.stderr
