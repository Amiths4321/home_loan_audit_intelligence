
import os

from celery import Celery
from celery.signals import setup_logging

from src.logging_setup import configure_logging


@setup_logging.connect
def _configure_worker_logging(**_kwargs):
    configure_logging("worker")


broker_url = os.environ.get(
    "CELERY_BROKER_URL",
    "redis://127.0.0.1:6379/0",
)

result_backend = os.environ.get(
    "CELERY_RESULT_BACKEND",
    "redis://127.0.0.1:6379/1",
)

celery_app = Celery(
    "home_loan_audit_intelligence",
    broker=broker_url,
    backend=result_backend,
    include=["src.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_time_limit=300,
    task_soft_time_limit=240,
    worker_prefetch_multiplier=1,
    timezone="UTC",
    enable_utc=True,

    broker_transport_options={
        "visibility_timeout": 600,
    },
    result_backend_transport_options={
        "visibility_timeout": 600,
    },
    visibility_timeout=600,

    worker_cancel_long_running_tasks_on_connection_loss=True,
)
