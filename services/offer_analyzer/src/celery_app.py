"""Celery application configuration for asynchronous offer processing."""

from celery import Celery

from services.common.config import get_settings

settings = get_settings()

celery = Celery(
    "offer_analyzer",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["services.offer_analyzer.src.tasks"],
)

celery.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
)
