from threading import Lock
from time import monotonic

from app.workers.celery_app import WORKER_QUEUE_NAMES

_started_at = monotonic()
_lock = Lock()
_http_requests_total = 0
_worker_jobs_total = 0
_worker_jobs_failed_total = 0


def record_http_request() -> None:
    global _http_requests_total
    with _lock:
        _http_requests_total += 1


def record_worker_job(status: str) -> None:
    global _worker_jobs_failed_total, _worker_jobs_total
    with _lock:
        _worker_jobs_total += 1
        if status == "failed":
            _worker_jobs_failed_total += 1


def get_metrics_snapshot() -> dict:
    with _lock:
        http_requests_total = _http_requests_total
        worker_jobs_total = _worker_jobs_total
        worker_jobs_failed_total = _worker_jobs_failed_total

    return {
        "http": {
            "requests_total": http_requests_total,
        },
        "process": {
            "healthy": True,
            "uptime_seconds": round(monotonic() - _started_at, 3),
        },
        "queues": {
            queue_name: {
                "configured": True,
            }
            for queue_name in WORKER_QUEUE_NAMES
        },
        "worker": {
            "jobs_failed_total": worker_jobs_failed_total,
            "jobs_total": worker_jobs_total,
        },
    }
