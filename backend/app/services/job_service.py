import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models import Document, Job, JobStatus
from app.redis_pubsub import publish_progress
from app.workers.tasks import process_document_job


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def get_job(db: Session, job_id: uuid.UUID) -> Job | None:
    return db.query(Job).filter(Job.id == job_id).first()


def enqueue_processing(db: Session, job_id: uuid.UUID, document_id: uuid.UUID) -> str:
    """Schedule Celery task; return celery task id."""
    job = db.query(Job).filter(Job.id == job_id).first()
    document = db.query(Document).filter(Document.id == document_id).first()
    if not job or not document:
        raise ValueError("Job or document not found for enqueue")

    async_result = process_document_job.delay(str(job.id))
    job.celery_task_id = async_result.id
    job.status = JobStatus.queued
    job.progress_percent = 0
    job.last_event = "job_queued"
    job.error_message = None
    db.commit()
    publish_progress(
        job.id,
        document.id,
        "job_queued",
        0,
        message="Job queued for worker",
    )
    return async_result.id


def retry_failed_job(db: Session, job_id: uuid.UUID) -> Job | None:
    """
    Idempotent retry: only failed jobs are re-queued; clears error and resets progress.
    """
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job or job.status != JobStatus.failed:
        return None
    document = db.query(Document).filter(Document.id == job.document_id).first()
    if not document:
        return None

    job.error_message = None
    job.progress_percent = 0
    job.last_event = "job_queued"
    job.status = JobStatus.queued
    job.updated_at = utcnow()
    db.commit()

    async_result = process_document_job.delay(str(job.id))
    job.celery_task_id = async_result.id
    db.commit()

    publish_progress(
        job.id,
        document.id,
        "job_queued",
        0,
        message="Retry: job re-queued",
    )
    return job
