import time
import uuid
from datetime import datetime, timezone

from app.celery_app import celery_app
from app.database import SessionLocal
from app.models import Document, Job, JobStatus
from app.processing.text_extraction import (
    extract_readable_text,
    infer_category,
    keywords_from_text,
    summary_from_text,
    title_from_text_or_filename,
)
from app.redis_pubsub import publish_progress


def utcnow():
    return datetime.now(timezone.utc)


def _emit(db, job: Job, document: Document, event: str, percent: int, message: str | None = None) -> None:
    job.progress_percent = percent
    job.last_event = event
    job.updated_at = utcnow()
    db.commit()
    publish_progress(job.id, document.id, event, percent, message=message)


@celery_app.task(bind=True, name="app.workers.tasks.process_document_job")
def process_document_job(self, job_id_str: str) -> dict:
    job_id = uuid.UUID(job_id_str)
    db = SessionLocal()
    job: Job | None = None
    document: Document | None = None
    try:
        job = db.query(Job).filter(Job.id == job_id).first()
        if not job:
            return {"ok": False, "error": "job not found"}
        document = db.query(Document).filter(Document.id == job.document_id).first()
        if not document:
            return {"ok": False, "error": "document not found"}

        job.status = JobStatus.processing
        job.celery_task_id = self.request.id
        db.commit()

        _emit(db, job, document, "job_started", 5, message="Worker picked up job")
        time.sleep(0.15)

        # --- Parsing: extract human-readable text (PDF via PyMuPDF only) ---
        _emit(db, job, document, "document_parsing_started", 12, message="Extracting text from document")
        time.sleep(0.1)

        clean_text, extraction_source = extract_readable_text(
            document.storage_path,
            content_type=document.content_type,
            original_filename=document.original_filename,
        )

        _emit(
            db,
            job,
            document,
            "document_parsing_completed",
            38,
            message="Clean text ready" if clean_text.strip() else "No text layer or unsupported format",
        )
        time.sleep(0.1)

        # --- Structured fields from clean text only (never raw PDF bytes) ---
        _emit(db, job, document, "field_extraction_started", 48, message="Generating structured fields")
        time.sleep(0.1)

        has_text = bool(clean_text.strip())
        title = title_from_text_or_filename(clean_text, document.original_filename)
        category = infer_category(clean_text) if has_text else "general"
        summary = (
            summary_from_text(clean_text, max_sentences=3, max_chars=500)
            if has_text
            else (
                "No extractable text found. For PDFs, ensure a text layer exists (not only scanned images)."
                if extraction_source == "pdf"
                else "No readable text content for this file type."
            )
        )
        keywords = keywords_from_text(clean_text, limit=12) if has_text else []

        if extraction_source == "unsupported" and not has_text:
            summary = (
                "This file type is not text-extracted here. Upload a PDF or plain text file (.txt, .md, etc.)."
            )

        parsed_status = "ok" if has_text else ("unsupported" if extraction_source == "unsupported" else "empty")

        result = {
            "title": title,
            "category": category,
            "summary": summary,
            "keywords": keywords,
            "status": "review_pending",
            "metadata": {
                "filename": document.original_filename,
                "content_type": document.content_type,
                "size_bytes": document.size_bytes,
                "parsed_status": parsed_status,
                "extraction_source": extraction_source,
            },
        }

        _emit(db, job, document, "field_extraction_completed", 85, message="Structured JSON ready")
        time.sleep(0.1)

        document.result_draft = result
        document.updated_at = utcnow()
        job.status = JobStatus.completed
        _emit(db, job, document, "final_result_stored", 95, message="Persisted draft result")
        time.sleep(0.1)

        _emit(db, job, document, "job_completed", 100, message="Processing complete")
        db.commit()

        return {"ok": True, "job_id": job_id_str}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        failed_job = db.query(Job).filter(Job.id == job_id).first()
        failed_doc = (
            db.query(Document).filter(Document.id == failed_job.document_id).first()
            if failed_job
            else None
        )
        if failed_job:
            failed_job.status = JobStatus.failed
            failed_job.error_message = str(exc)
            failed_job.last_event = "job_failed"
            failed_job.updated_at = utcnow()
            db.commit()
            if failed_doc:
                publish_progress(
                    failed_job.id,
                    failed_doc.id,
                    "job_failed",
                    failed_job.progress_percent,
                    message=str(exc),
                    detail={"error": str(exc)},
                )
        return {"ok": False, "error": str(exc)}
    finally:
        db.close()
