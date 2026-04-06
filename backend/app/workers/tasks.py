import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.celery_app import celery_app
from app.database import SessionLocal
from app.models import Document, Job, JobStatus
from app.redis_pubsub import publish_progress


def utcnow():
    return datetime.now(timezone.utc)


def _read_text_preview(path: str, max_chars: int = 8000) -> str:
    p = Path(path)
    if not p.exists():
        return ""
    try:
        raw = p.read_bytes()[: max_chars * 4]
        return raw.decode("utf-8", errors="replace")[:max_chars]
    except OSError:
        return ""


def _simple_keywords(text: str, limit: int = 12) -> list[str]:
    words = re.findall(r"[A-Za-z]{4,}", text.lower())
    freq: dict[str, int] = {}
    for w in words:
        freq[w] = freq.get(w, 0) + 1
    ranked = sorted(freq.items(), key=lambda x: (-x[1], x[0]))
    return [w for w, _ in ranked[:limit]]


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
        time.sleep(0.4)

        _emit(db, job, document, "document_parsing_started", 15, message="Parsing document")
        time.sleep(0.6)
        text = _read_text_preview(document.storage_path)
        if not text.strip():
            text = f"(No text extracted — binary or empty file: {document.original_filename})"

        _emit(db, job, document, "document_parsing_completed", 40, message="Parsing finished")
        time.sleep(0.3)

        _emit(db, job, document, "field_extraction_started", 50, message="Extracting structured fields")
        time.sleep(0.5)

        title_guess = document.original_filename.rsplit(".", 1)[0].replace("_", " ").replace("-", " ")[:120]
        keywords = _simple_keywords(text)
        category = "general"
        if any(k in text.lower() for k in ("invoice", "total", "due")):
            category = "finance"
        elif any(k in text.lower() for k in ("resume", "experience", "education")):
            category = "hr"

        summary_source = text[:500].replace("\n", " ").strip()
        summary = summary_source[:280] + ("…" if len(summary_source) > 280 else "")

        result = {
            "title": title_guess or document.original_filename,
            "category": category,
            "summary": summary,
            "keywords": keywords,
            "status": "review_pending",
            "metadata": {
                "filename": document.original_filename,
                "content_type": document.content_type,
                "size_bytes": document.size_bytes,
                "parsed_status": "ok" if text else "empty",
            },
        }

        _emit(db, job, document, "field_extraction_completed", 85, message="Structured fields ready")
        time.sleep(0.3)

        document.result_draft = result
        document.updated_at = utcnow()
        job.status = JobStatus.completed
        _emit(db, job, document, "final_result_stored", 95, message="Persisted draft result")
        time.sleep(0.2)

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
