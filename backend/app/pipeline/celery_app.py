"""Celery app (AI pipeline: Celery worker in ARCH.png).

Queues: 'gpu' = segmentation only, consumed by GPU workers (decided 2026-12-09); on a PC without a
GPU the opt-in compose profile 'cpu-seg' runs it on the CPU (decided 2026-12-10, slow);
'cpu' = geometry analysis, export, report."""
from celery import Celery

from ..config import get_settings

_s = get_settings()
celery_app = Celery("dental_cad", broker=_s.redis_url, backend=_s.redis_url, include=["app.pipeline.tasks"])
celery_app.conf.update(task_acks_late=True, worker_prefetch_multiplier=1, task_default_queue="cpu",
                       task_routes={"pipeline.segment": {"queue": "gpu"}},
                       broker_transport_options={"visibility_timeout": _s.broker_visibility_timeout_s},
                       result_backend_transport_options={"visibility_timeout": _s.broker_visibility_timeout_s})
app = celery_app  # `celery -A app.pipeline.celery_app` finds `app`


@celery_app.task(name="worker.ping")
def ping() -> str:
    return "pong"
