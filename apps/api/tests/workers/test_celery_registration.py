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
    "app.workers.tasks.render_pbr_scene",
    "app.workers.tasks.process_shadow_pbr_case",
    "app.workers.tasks.reconcile_shadow_evaluation_cases",
    "app.workers.tasks.expire_stale_render_jobs",
    "quantity.export",
}
missing_tasks = required_tasks.difference(celery_app.tasks)
if missing_tasks:
    raise SystemExit(f"missing Celery tasks: {sorted(missing_tasks)}")
""",
        ],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0, result.stderr
