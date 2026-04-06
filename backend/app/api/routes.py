import json
import uuid
from pathlib import Path

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import PlainTextResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal, get_db
from app.models import Job, JobStatus
from app.redis_pubsub import job_channel
from app.schemas import (
    DocumentCreateResponse,
    DocumentDetail,
    DocumentListItem,
    DocumentUpdateDraft,
    FinalizeResponse,
    RetryResponse,
)
from app.celery_app import celery_app
from app.services import document_service, job_service

router = APIRouter(prefix="/api")

MAX_BYTES = settings.max_upload_mb * 1024 * 1024


@router.post("/documents/upload", response_model=list[DocumentCreateResponse])
async def upload_documents(
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
) -> list[DocumentCreateResponse]:
    if not files:
        raise HTTPException(status_code=400, detail="No files uploaded")
    upload_root = Path(settings.upload_dir)
    upload_root.mkdir(parents=True, exist_ok=True)
    results: list[DocumentCreateResponse] = []

    for upload in files:
        raw = await upload.read()
        if len(raw) > MAX_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"File {upload.filename} exceeds max size {settings.max_upload_mb} MB",
            )
        stored_name = f"{uuid.uuid4().hex}_{upload.filename or 'unnamed'}"
        path = upload_root / stored_name
        path.write_bytes(raw)

        doc, job = document_service.create_document_with_job(
            db,
            stored_filename=stored_name,
            original_filename=upload.filename or stored_name,
            content_type=upload.content_type,
            size_bytes=len(raw),
            storage_path=str(path.resolve()),
        )
        job_service.enqueue_processing(db, job.id, doc.id)
        results.append(
            DocumentCreateResponse(
                document_id=doc.id,
                job_id=job.id,
                status=job.status,
            )
        )
    return results


@router.get("/documents", response_model=list[DocumentListItem])
def list_documents(
    q: str | None = Query(None, description="Search original filename"),
    status: JobStatus | None = Query(None),
    sort: str = Query(
        "created_at_desc",
        description="created_at_desc | created_at_asc | name_asc | name_desc",
    ),
    db: Session = Depends(get_db),
) -> list:
    if sort not in ("created_at_desc", "created_at_asc", "name_asc", "name_desc"):
        raise HTTPException(status_code=400, detail="Invalid sort parameter")
    docs = document_service.list_documents(db, q=q, status=status, sort=sort)
    return docs


@router.get("/documents/{document_id}", response_model=DocumentDetail)
def get_document(document_id: uuid.UUID, db: Session = Depends(get_db)):
    doc = document_service.get_document(db, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


@router.get("/jobs/{job_id}/progress")
def get_job_progress(job_id: uuid.UUID, db: Session = Depends(get_db)):
    """Polling fallback: latest job row + last event."""
    job = job_service.get_job(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return {
        "job_id": str(job.id),
        "document_id": str(job.document_id),
        "status": job.status.value,
        "progress_percent": job.progress_percent,
        "last_event": job.last_event,
        "error_message": job.error_message,
    }


@router.get("/jobs/{job_id}/progress/stream")
async def stream_job_progress(job_id: uuid.UUID):
    """
    Server-Sent Events stream fed by Redis Pub/Sub on channel `job:{job_id}`.
    Emits current DB snapshot first, then live worker events.
    """
    db = SessionLocal()
    try:
        job = job_service.get_job(db, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        snap = {
            "event": job.last_event or "snapshot",
            "job_id": str(job.id),
            "document_id": str(job.document_id),
            "progress_percent": job.progress_percent,
            "message": None,
            "detail": {
                "status": job.status.value,
                "error_message": job.error_message,
            },
        }
    finally:
        db.close()

    async def event_generator():
        yield f"data: {json.dumps(snap)}\n\n"

        r = aioredis.from_url(settings.redis_url, decode_responses=True)
        pubsub = r.pubsub()
        await pubsub.subscribe(job_channel(job_id))
        try:
            async for message in pubsub.listen():
                if message["type"] != "message":
                    continue
                payload = message.get("data")
                if payload:
                    yield f"data: {payload}\n\n"
        finally:
            await pubsub.unsubscribe(job_channel(job_id))
            await pubsub.close()
            await r.aclose()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: uuid.UUID, db: Session = Depends(get_db)):
    """Best-effort revoke of Celery task (bonus: cancellation)."""
    job = job_service.get_job(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status not in (JobStatus.queued, JobStatus.processing):
        raise HTTPException(status_code=400, detail="Job cannot be cancelled in current state")
    if job.celery_task_id:
        celery_app.control.revoke(job.celery_task_id, terminate=False)
    job.status = JobStatus.failed
    job.error_message = "Cancelled by user"
    job.last_event = "job_failed"
    db.commit()
    doc = document_service.get_document(db, job.document_id)
    if doc:
        from app.redis_pubsub import publish_progress

        publish_progress(
            job.id,
            doc.id,
            "job_failed",
            job.progress_percent,
            message="Cancelled by user",
        )
    return {"ok": True, "job_id": str(job.id)}


@router.post("/jobs/{job_id}/retry", response_model=RetryResponse)
def retry_job(job_id: uuid.UUID, db: Session = Depends(get_db)):
    job = job_service.retry_failed_job(db, job_id)
    if not job:
        raise HTTPException(status_code=400, detail="Job not found or not in failed state")
    return RetryResponse(job_id=job.id, celery_task_id=job.celery_task_id, status=job.status)


@router.patch("/documents/{document_id}/result")
def update_result(document_id: uuid.UUID, body: DocumentUpdateDraft, db: Session = Depends(get_db)):
    doc = document_service.update_draft(db, document_id, body.result_draft)
    if not doc:
        raise HTTPException(status_code=400, detail="Cannot update (missing, or already finalized)")
    return {"document_id": str(doc.id), "result_draft": doc.result_draft}


@router.post("/documents/{document_id}/finalize", response_model=FinalizeResponse)
def finalize_document(document_id: uuid.UUID, db: Session = Depends(get_db)):
    doc = document_service.finalize_document(db, document_id)
    if not doc:
        raise HTTPException(
            status_code=400,
            detail="Cannot finalize: document missing, not completed, no draft, or already finalized",
        )
    return FinalizeResponse(
        document_id=doc.id,
        is_finalized=doc.is_finalized,
        finalized_at=doc.finalized_at,
    )


@router.get("/export/finalized")
def export_finalized(
    format: str = Query("json", description="json or csv"),
    db: Session = Depends(get_db),
):
    if format == "json":
        body = document_service.export_finalized_json(db)
        return PlainTextResponse(
            body,
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="finalized_export.json"'},
        )
    if format == "csv":
        body = document_service.export_finalized_csv(db)
        return PlainTextResponse(
            body,
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="finalized_export.csv"'},
        )
    raise HTTPException(status_code=400, detail="format must be json or csv")


@router.get("/health")
def health():
    return {"status": "ok"}
