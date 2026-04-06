# Async Document Processing Workflow

Full-stack reference implementation: upload documents, queue **Celery** jobs, stream **Redis Pub/Sub** progress to the browser via **Server-Sent Events (SSE)**, persist metadata and results in **PostgreSQL**, review/edit drafts, finalize, and export **JSON/CSV**.

## Architecture

| Layer | Technology |
|--------|------------|
| UI | Next.js 14 (App Router) + TypeScript |
| API | FastAPI (Python 3.12) |
| DB | PostgreSQL |
| Queue / results | Redis (Celery broker + result backend) |
| Progress | Redis **Pub/Sub** channels `job:{job_id}` |
| Workers | Celery worker process |

**Flow**

1. Client uploads files → API stores bytes on disk, inserts `documents` + `jobs` rows, returns IDs.
2. API enqueues `process_document_job.delay(job_id)` — **no parsing in the HTTP handler**.
3. Worker runs multi-step pipeline, updates `jobs` (status, `progress_percent`, `last_event`), writes `documents.result_draft`, and **publishes** each stage to Redis.
4. UI opens `EventSource` on `/api/jobs/{id}/progress/stream`; FastAPI subscribes to the same Redis channel and forwards messages as SSE.
5. User edits JSON draft, saves, finalizes; exports read finalized rows only.

```
┌─────────┐  upload   ┌─────────┐  enqueue   ┌─────────┐
│ Next.js │ ────────► │ FastAPI │ ────────►  │  Redis  │
└────┬────┘           └────┬────┘            │ broker  │
     │ SSE progress        │                  └────┬────┘
     │◄────────────────────┤◄── Pub/Sub ──────────┤
     │                     │                      │
     │              ┌──────▼──────┐         ┌──────▼──────┐
     │              │  PostgreSQL │ ◄────── │   Celery    │
     │              └─────────────┘         │   worker   │
     │                                        └────────────┘
```

## Prerequisites

- Docker & Docker Compose **or**
- Python 3.11+, Node 20+, PostgreSQL 16+, Redis 7+

## Run with Docker Compose (recommended)

From the repository root:

```bash
docker compose up --build
```

- API: [http://localhost:8000](http://localhost:8000) — OpenAPI: [http://localhost:8000/docs](http://localhost:8000/docs)
- UI: [http://localhost:3000](http://localhost:3000)
- Postgres: `localhost:5432` (user `docuser`, password `docpass`, db `docworkflow`)

`api` and `worker` share a named volume for `./uploads` so the worker can read uploaded files.

## Local development (without Docker)

### 1. PostgreSQL & Redis

Create database `docworkflow` and a user, or use defaults from `.env.example`.

### 2. Backend

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate   # Windows
# source .venv/bin/activate  # macOS/Linux
pip install -r requirements.txt
copy ..\.env.example .env   # adjust paths; set variables for your machine
mkdir uploads
uvicorn app.main:app --reload --port 8000
```

### 3. Celery worker (separate terminal)

```bash
cd backend
.venv\Scripts\activate
celery -A app.celery_app worker --loglevel=info
```

### 4. Frontend

```bash
cd frontend
npm install
copy ..\.env.example .env.local   # set NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev
```

## Tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest
```

Uses SQLite by default (see `tests/conftest.py`) so Postgres is not required for the smoke test.

## API summary

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/api/documents/upload` | Multipart `files` (repeat field) |
| GET | `/api/documents` | List + `q`, `status`, `sort` |
| GET | `/api/documents/{id}` | Detail + job |
| GET | `/api/jobs/{id}/progress` | Polling snapshot |
| GET | `/api/jobs/{id}/progress/stream` | **SSE** (Redis Pub/Sub) |
| POST | `/api/jobs/{id}/retry` | Retry **failed** jobs only (idempotent) |
| POST | `/api/jobs/{id}/cancel` | Best-effort Celery revoke (bonus) |
| PATCH | `/api/documents/{id}/result` | Save `result_draft` JSON |
| POST | `/api/documents/{id}/finalize` | Copy draft → final (locks edits) |
| GET | `/api/export/finalized?format=json\|csv` | Download export |

Example upload with curl (multipart field name must be `files`):

```bash
curl -X POST http://localhost:8000/api/documents/upload -F "files=@samples/sample_resume.txt"
```

## Sample files & exports

- Text fixtures: [`samples/`](samples/)
- Example finalized JSON shape: [`samples/export_example.json`](samples/export_example.json)

## Processing stages (worker)

Events align with the assignment (simulated delays + simple text/metadata extraction):

- `job_queued` / `job_started`
- `document_parsing_started` / `document_parsing_completed`
- `field_extraction_started` / `field_extraction_completed`
- `final_result_stored`
- `job_completed` or `job_failed`

## Assumptions & tradeoffs

- **File storage** is local disk with a shared Docker volume between API and worker (good for demo; S3/GCS would be the production upgrade).
- **Auth** is not implemented (listed as bonus); API is open on the LAN you expose.
- **Exports** include only **finalized** documents to match “final result” semantics.
- **Cancel** uses `revoke(terminate=False)`; the running task may still finish unless you extend with revocation checks inside the task.
- **Large files**: `MAX_UPLOAD_MB` caps size; streaming uploads/chunked storage are out of scope for this sample.

## Limitations

- No OCR / ML: extraction is heuristic (filename, keyword frequency, simple category rules).
- SSE reconnects automatically in the browser, but there is no durable event log table (only `last_event` + optional client log).
- PostgreSQL-specific types are used (`UUID`); tests override with SQLite via env.

## Demo video (submission)

Record a **3–5 minute** screen capture showing: upload → live progress → completed draft → edit → finalize → JSON/CSV export. Mention Docker Compose or local terminals used.

## AI tools disclosure

This project was built with assistance from **AI coding tools** (architecture, scaffolding, and documentation). All runtime behavior was designed to meet the stated constraints: **Celery off the request path**, **Redis Pub/Sub for progress**, **PostgreSQL persistence**, and **Next.js + TypeScript** frontend.

## License

MIT (adjust as needed for your submission).
