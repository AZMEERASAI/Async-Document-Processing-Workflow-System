import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.models import JobStatus


class ProgressEvent(BaseModel):
    event: str
    job_id: uuid.UUID
    document_id: uuid.UUID
    progress_percent: int = 0
    message: str | None = None
    detail: dict[str, Any] | None = None


class DocumentCreateResponse(BaseModel):
    document_id: uuid.UUID
    job_id: uuid.UUID
    status: JobStatus


class JobSummary(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    status: JobStatus
    progress_percent: int
    last_event: str | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class DocumentListItem(BaseModel):
    id: uuid.UUID
    original_filename: str
    content_type: str | None
    size_bytes: int
    is_finalized: bool
    finalized_at: datetime | None
    created_at: datetime
    job: JobSummary

    model_config = {"from_attributes": True}


class DocumentDetail(BaseModel):
    id: uuid.UUID
    stored_filename: str
    original_filename: str
    content_type: str | None
    size_bytes: int
    result_draft: dict[str, Any] | None
    result_final: dict[str, Any] | None
    is_finalized: bool
    finalized_at: datetime | None
    created_at: datetime
    updated_at: datetime
    job: JobSummary

    model_config = {"from_attributes": True}


class DocumentUpdateDraft(BaseModel):
    result_draft: dict[str, Any] = Field(..., description="Structured fields to save as draft")


class RetryResponse(BaseModel):
    job_id: uuid.UUID
    celery_task_id: str | None
    status: JobStatus


class FinalizeResponse(BaseModel):
    document_id: uuid.UUID
    is_finalized: bool
    finalized_at: datetime | None


class ListQueryParams(BaseModel):
    q: str | None = None
    status: JobStatus | None = None
    sort: str = "created_at_desc"  # created_at_desc, created_at_asc, name_asc, name_desc
