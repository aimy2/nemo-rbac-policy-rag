from celery import Celery

from app.logging_config import setup_logging
from app.settings import get_settings

_s = get_settings()
setup_logging(_s.log_level)

celery_app = Celery("policyguard", broker=_s.redis_url)
celery_app.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    broker_connection_retry_on_startup=True,
    worker_hijack_root_logger=False,
    imports=("app.worker.tasks",),
)
