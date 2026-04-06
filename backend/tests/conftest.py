"""Use SQLite for fast unit tests (no Postgres required)."""

import os

# Must run before `app` package imports settings
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_docworkflow.db")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("CELERY_BROKER_URL", "redis://localhost:6379/0")
os.environ.setdefault("CELERY_RESULT_BACKEND", "redis://localhost:6379/1")
os.environ.setdefault("UPLOAD_DIR", "./test_uploads")
