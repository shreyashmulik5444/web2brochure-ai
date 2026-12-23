"""Database setup and ORM models for Web2Brochure AI.

Defaults to SQLite (data/jobs.db) for zero-friction local runs and switches
to PostgreSQL when DATABASE_URL is set in the environment or .env file.
"""
from collections.abc import Generator
from datetime import datetime, timezone
from enum import Enum

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    create_engine,
    func,
    select,
    update,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from config import DATABASE_URL, ensure_directories


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class JobStatus(str, Enum):
    """Allowed lifecycle states for a brochure generation job."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


# Ensure data/ exists before SQLite tries to create jobs.db
_IS_SQLITE = DATABASE_URL.startswith("sqlite")
if _IS_SQLITE:
    ensure_directories()

# pool_pre_ping auto-recovers dropped Postgres connections;
# check_same_thread=False is SQLite-only so FastAPI threads/tasks share the pool safely.
_engine_kwargs: dict = {"pool_pre_ping": True}
if _IS_SQLITE:
    _engine_kwargs["connect_args"] = {"check_same_thread": False}

engine = create_engine(DATABASE_URL, **_engine_kwargs)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,  # Keep attributes readable after commit in background tasks
)


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


class BrochureJob(Base):
    """Tracks metadata, live progress, and benchmark stats for each UUID job.

    Artifact files (JSON/MD/HTML/PDF) stay on disk under data/jobs/<id>/ and
    outputs/jobs/<id>/ rather than inside DB rows or hardcoded absolute paths.
    """

    __tablename__ = "brochure_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    company_name: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Stored as indexed String rather than native DB ENUM to keep Postgres migrations easy
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=JobStatus.QUEUED.value,
        index=True,
    )
    current_step: Mapped[str | None] = mapped_column(String(100), nullable=True)
    progress_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    create_pdf: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # Execution & benchmark metrics
    model_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    selected_links_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pages_requested: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pages_succeeded: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_per_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Lifecycle timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, index=True
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


def init_db() -> None:
    """Create database tables if they do not exist yet."""
    Base.metadata.create_all(bind=engine)


def mark_stale_jobs_failed() -> int:
    """Mark any jobs stuck in queued/running (after a crash/restart) as failed."""
    with SessionLocal() as db:
        stmt = (
            update(BrochureJob)
            .where(
                BrochureJob.status.in_(
                    [JobStatus.QUEUED.value, JobStatus.RUNNING.value]
                )
            )
            .values(
                status=JobStatus.FAILED.value,
                current_step="Interrupted",
                error_message="Server restarted before this job finished.",
                updated_at=utc_now(),
            )
        )
        result = db.execute(stmt)
        db.commit()
        return result.rowcount or 0


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields one isolated DB session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


if __name__ == "__main__":
    init_db()
    with SessionLocal() as session:
        total = session.scalar(select(func.count()).select_from(BrochureJob)) or 0
    print(f"Database ready | dialect={engine.dialect.name} | brochure_jobs rows={total}")