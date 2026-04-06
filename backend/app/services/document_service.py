import csv
import io
import json
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session, contains_eager, joinedload

from app.models import Document, Job, JobStatus


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def create_document_with_job(
    db: Session,
    *,
    stored_filename: str,
    original_filename: str,
    content_type: str | None,
    size_bytes: int,
    storage_path: str,
) -> tuple[Document, Job]:
    doc = Document(
        stored_filename=stored_filename,
        original_filename=original_filename,
        content_type=content_type,
        size_bytes=size_bytes,
        storage_path=storage_path,
    )
    db.add(doc)
    db.flush()
    job = Job(document_id=doc.id, status=JobStatus.queued, progress_percent=0, last_event="job_queued")
    db.add(job)
    db.commit()
    db.refresh(doc)
    db.refresh(job)
    return doc, job


def list_documents(
    db: Session,
    *,
    q: str | None,
    status: JobStatus | None,
    sort: str,
) -> list[Document]:
    query = (
        db.query(Document)
        .join(Job, Job.document_id == Document.id)
        .options(contains_eager(Document.job))
    )

    if q:
        like = f"%{q}%"
        query = query.filter(Document.original_filename.ilike(like))

    if status is not None:
        query = query.filter(Job.status == status)

    if sort == "created_at_asc":
        query = query.order_by(Document.created_at.asc())
    elif sort == "name_asc":
        query = query.order_by(Document.original_filename.asc())
    elif sort == "name_desc":
        query = query.order_by(Document.original_filename.desc())
    else:
        query = query.order_by(Document.created_at.desc())

    return list(query.all())


def get_document(db: Session, document_id: uuid.UUID) -> Document | None:
    return (
        db.query(Document)
        .options(joinedload(Document.job))
        .filter(Document.id == document_id)
        .first()
    )


def update_draft(db: Session, document_id: uuid.UUID, result_draft: dict) -> Document | None:
    doc = get_document(db, document_id)
    if not doc or doc.is_finalized:
        return None
    doc.result_draft = result_draft
    doc.updated_at = utcnow()
    db.commit()
    db.refresh(doc)
    return doc


def finalize_document(db: Session, document_id: uuid.UUID) -> Document | None:
    doc = get_document(db, document_id)
    if not doc or doc.is_finalized:
        return None
    if doc.job.status != JobStatus.completed:
        return None
    if not doc.result_draft:
        return None
    now = utcnow()
    doc.result_final = dict(doc.result_draft)
    doc.is_finalized = True
    doc.finalized_at = now
    doc.updated_at = now
    db.commit()
    db.refresh(doc)
    return doc


def export_finalized_json(db: Session) -> str:
    rows = db.query(Document).filter(Document.is_finalized.is_(True)).order_by(Document.finalized_at.asc()).all()
    data = [
        {
            "document_id": str(d.id),
            "original_filename": d.original_filename,
            "finalized_at": d.finalized_at.isoformat() if d.finalized_at else None,
            "result": d.result_final,
        }
        for d in rows
    ]
    return json.dumps(data, indent=2)


def export_finalized_csv(db: Session) -> str:
    rows = db.query(Document).filter(Document.is_finalized.is_(True)).order_by(Document.finalized_at.asc()).all()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "document_id",
            "original_filename",
            "finalized_at",
            "title",
            "category",
            "summary",
            "keywords",
            "status",
        ]
    )
    for d in rows:
        r = d.result_final or {}
        meta = r.get("metadata") or {}
        keywords = r.get("keywords") or []
        kw = ";".join(keywords) if isinstance(keywords, list) else str(keywords)
        writer.writerow(
            [
                str(d.id),
                d.original_filename,
                d.finalized_at.isoformat() if d.finalized_at else "",
                r.get("title", ""),
                r.get("category", ""),
                (r.get("summary") or "").replace("\n", " ")[:2000],
                kw,
                r.get("status", meta.get("parsed_status", "")),
            ]
        )
    return buffer.getvalue()
