"""Asynchronous processing: a PostgreSQL job queue and its worker (ADR-0011).

Semantics, in one place:
- enqueue takes the caller's Connection, so a job commits or rolls back with
  the change that warrants it (ADR-0002). The idempotency key
  (<kind>:<sha256>) makes re-enqueueing the same content a no-op.
- claim is its own short transaction: FOR UPDATE SKIP LOCKED picks a due
  queued job or a running job whose lease expired, marks it running, and
  increments attempts. The processor runs outside any transaction.
- complete and fail are fenced on (locked_by, attempts): a worker whose
  lease was reclaimed cannot change anything.
- attempts count at claim, so a job that keeps killing its worker still
  reaches max_attempts and dead-letters.
- every timestamp comes from the database clock, never the worker's.
Job lifecycle is operational state, not business events: no audit rows.
"""

import logging
import os
import random
import socket
import time
import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import exists, func, or_, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import OperationalError

from archivum.content import ContentStore
from archivum.db.tables import blobs, document_versions, processing_jobs, representations
from archivum.domain import new_id
from archivum.processing.processors import DocumentProcessor, default_registry

log = logging.getLogger(__name__)

LEASE_SECONDS = 300
BACKOFF_BASE_SECONDS = 10.0
BACKOFF_CAP_SECONDS = 600.0
POLL_INTERVAL_SECONDS = 2.0
_MAX_ERROR_LENGTH = 2000


@dataclass(frozen=True)
class Job:
    id: uuid.UUID
    kind: str
    blob_id: uuid.UUID
    attempts: int
    max_attempts: int
    locked_by: str
    payload: dict


# ── enqueue (caller's transaction) ─────────────────────────────────────────


def enqueue(
    conn: Connection, *, kind: str, blob_id: uuid.UUID, sha256: bytes, payload: dict
) -> bool:
    """Schedule `kind` for this content. Returns False when the content was
    already scheduled (idempotent no-op)."""
    # RETURNING, not rowcount: SQLAlchemy reports rowcount -1 for this INSERT
    inserted = conn.execute(
        pg_insert(processing_jobs)
        .values(
            id=new_id(),
            kind=kind,
            blob_id=blob_id,
            idempotency_key=f"{kind}:{sha256.hex()}",
            payload=payload,
        )
        .on_conflict_do_nothing(index_elements=["idempotency_key"])
        .returning(processing_jobs.c.id)
    ).first()
    return inserted is not None


def _planned_jobs(
    registry: dict[str, DocumentProcessor],
    *,
    mime_type: str,
    document_id: uuid.UUID,
    version_number: int,
) -> list[tuple[str, dict]]:
    """(kind, payload) for every registered processor supporting this MIME type."""
    payload = {
        "document_id": str(document_id),
        "version_number": version_number,
        "mime_type": mime_type,
    }
    return [(p.kind, payload) for p in registry.values() if p.supports(mime_type)]


def enqueue_for_version(
    conn: Connection,
    *,
    blob_id: uuid.UUID,
    sha256: bytes,
    mime_type: str,
    document_id: uuid.UUID,
    version_number: int,
    registry: dict[str, DocumentProcessor] | None = None,
) -> int:
    """Enqueue every registered processor that supports this MIME type.
    Returns how many jobs were newly scheduled."""
    planned = _planned_jobs(
        registry or default_registry(),
        mime_type=mime_type, document_id=document_id, version_number=version_number,
    )
    return sum(
        enqueue(conn, kind=kind, blob_id=blob_id, sha256=sha256, payload=payload)
        for kind, payload in planned
    )


# ── claim / complete / fail (short transactions of their own) ──────────────


def claim(engine: Engine, worker_id: str, lease_seconds: float = LEASE_SECONDS) -> Job | None:
    with engine.begin() as conn:
        while True:
            row = conn.execute(
                select(
                    processing_jobs.c.id,
                    processing_jobs.c.state,
                    processing_jobs.c.attempts,
                    processing_jobs.c.max_attempts,
                )
                .where(
                    or_(
                        (processing_jobs.c.state == "queued")
                        & (processing_jobs.c.run_after <= func.now()),
                        (processing_jobs.c.state == "running")
                        & (processing_jobs.c.lease_expires_at < func.now()),
                    )
                )
                .order_by(processing_jobs.c.run_after, processing_jobs.c.id)
                .with_for_update(skip_locked=True)
                .limit(1)
            ).first()
            if row is None:
                return None
            if row.state == "running" and row.attempts >= row.max_attempts:
                # Its final attempt died mid-run (lease expired): dead-letter
                # instead of running it again, then look for the next job.
                conn.execute(
                    update(processing_jobs)
                    .where(processing_jobs.c.id == row.id)
                    .values(
                        state="dead",
                        lease_expires_at=None,
                        locked_by=None,
                        last_error="lease expired during final attempt",
                        updated_at=func.now(),
                        finished_at=func.now(),
                    )
                )
                log.warning("job %s dead: lease expired during final attempt", row.id)
                continue
            job = conn.execute(
                update(processing_jobs)
                .where(processing_jobs.c.id == row.id)
                .values(
                    state="running",
                    attempts=processing_jobs.c.attempts + 1,
                    lease_expires_at=func.now() + timedelta(seconds=lease_seconds),
                    locked_by=worker_id,
                    updated_at=func.now(),
                )
                .returning(
                    processing_jobs.c.id,
                    processing_jobs.c.kind,
                    processing_jobs.c.blob_id,
                    processing_jobs.c.attempts,
                    processing_jobs.c.max_attempts,
                    processing_jobs.c.locked_by,
                    processing_jobs.c.payload,
                )
            ).one()
            return Job(**job._mapping)


def _fenced(job: Job):
    return (
        (processing_jobs.c.id == job.id)
        & (processing_jobs.c.state == "running")
        & (processing_jobs.c.locked_by == job.locked_by)
        & (processing_jobs.c.attempts == job.attempts)
    )


def complete(
    engine: Engine, job: Job, *, representation: str, text: str, processor_version: str
) -> bool:
    """Persist the result and mark the job succeeded, atomically. Returns
    False (writing nothing) when the lease was lost to another worker."""
    with engine.begin() as conn:
        marked = conn.execute(
            update(processing_jobs)
            .where(_fenced(job))
            .values(
                state="succeeded",
                lease_expires_at=None,
                locked_by=None,
                last_error=None,
                updated_at=func.now(),
                finished_at=func.now(),
            )
        ).rowcount
        if not marked:
            return False
        stmt = pg_insert(representations).values(
            blob_id=job.blob_id,
            kind=representation,
            text=text,
            processor_version=processor_version,
        )
        conn.execute(
            stmt.on_conflict_do_update(
                index_elements=["blob_id", "kind"],
                set_={
                    "text": stmt.excluded.text,
                    "processor_version": stmt.excluded.processor_version,
                    "created_at": func.now(),
                },
            )
        )
        return True


def backoff_seconds(
    attempts: int,
    base: float = BACKOFF_BASE_SECONDS,
    cap: float = BACKOFF_CAP_SECONDS,
) -> float:
    """Exponential backoff with jitter in [75%, 100%] of the nominal delay,
    so delays strictly grow until the cap."""
    nominal = min(cap, base * 2 ** (attempts - 1))
    return nominal * random.uniform(0.75, 1.0)


def fail(
    engine: Engine,
    job: Job,
    error: str,
    *,
    backoff_base: float = BACKOFF_BASE_SECONDS,
    backoff_cap: float = BACKOFF_CAP_SECONDS,
) -> str | None:
    """Record a failed attempt: dead once attempts are exhausted, otherwise
    back to queued after a backoff. Returns the new state, or None when the
    lease was lost (nothing changed)."""
    error = error[:_MAX_ERROR_LENGTH]
    if job.attempts >= job.max_attempts:
        values = {"state": "dead", "finished_at": func.now()}
    else:
        delay = backoff_seconds(job.attempts, backoff_base, backoff_cap)
        values = {"state": "queued", "run_after": func.now() + timedelta(seconds=delay)}
    with engine.begin() as conn:
        changed = conn.execute(
            update(processing_jobs)
            .where(_fenced(job))
            .values(
                lease_expires_at=None,
                locked_by=None,
                last_error=error,
                updated_at=func.now(),
                **values,
            )
        ).rowcount
    return values["state"] if changed else None


def requeue_dead(engine: Engine, job_id: uuid.UUID) -> bool:
    """Give a dead job a fresh set of attempts. Returns False if the job is
    not dead."""
    with engine.begin() as conn:
        return bool(
            conn.execute(
                update(processing_jobs)
                .where(processing_jobs.c.id == job_id, processing_jobs.c.state == "dead")
                .values(
                    state="queued",
                    attempts=0,
                    run_after=func.now(),
                    finished_at=None,
                    updated_at=func.now(),
                )
            ).rowcount
        )


# ── operator commands (ADR-0012) ───────────────────────────────────────────


def requeue_all_dead(engine: Engine) -> int:
    """requeue_dead for every dead job, in one statement. Returns the count."""
    with engine.begin() as conn:
        return conn.execute(
            update(processing_jobs)
            .where(processing_jobs.c.state == "dead")
            .values(
                state="queued",
                attempts=0,
                run_after=func.now(),
                finished_at=None,
                updated_at=func.now(),
            )
        ).rowcount


def list_jobs(engine: Engine, *, state: str | None = None, limit: int = 50) -> list[dict]:
    """Jobs, most recently updated first."""
    query = select(
        processing_jobs.c.id,
        processing_jobs.c.kind,
        processing_jobs.c.state,
        processing_jobs.c.attempts,
        processing_jobs.c.max_attempts,
        processing_jobs.c.updated_at,
        processing_jobs.c.last_error,
    )
    if state is not None:
        query = query.where(processing_jobs.c.state == state)
    query = query.order_by(processing_jobs.c.updated_at.desc(), processing_jobs.c.id).limit(limit)
    with engine.connect() as conn:
        return [dict(row._mapping) for row in conn.execute(query)]


@dataclass(frozen=True)
class BackfillResult:
    scanned: int  # versions examined
    enqueued: int  # jobs newly scheduled (or that would be, on a dry run)
    skipped: int  # versions that yielded no new job: already scheduled or unsupported


def backfill(
    engine: Engine,
    *,
    dry_run: bool = False,
    batch_size: int = 500,
    registry: dict[str, DocumentProcessor] | None = None,
) -> BackfillResult:
    """Enqueue processing for every version that lacks it — content stored
    before V0.5a. Oldest version first, so shared content gets the payload
    live ingest would have given it. One transaction per batch; safe to
    re-run or interrupt, since enqueue is idempotent. A dry run only reads.
    A version committed mid-run with a created_at behind the cursor can be
    passed over; harmless, because its own transaction enqueued its jobs."""
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    registry = registry or default_registry()
    scanned = enqueued = skipped = 0
    seen: set[str] = set()  # dry run: keys this run would already have inserted
    cursor = None
    while True:
        query = (
            select(
                document_versions.c.id,
                document_versions.c.created_at,
                document_versions.c.document_id,
                document_versions.c.version_number,
                document_versions.c.mime_type,
                document_versions.c.blob_id,
                blobs.c.sha256,
            )
            .select_from(document_versions.join(blobs, document_versions.c.blob_id == blobs.c.id))
            .order_by(document_versions.c.created_at, document_versions.c.id)
            .limit(batch_size)
        )
        if cursor is not None:
            query = query.where(
                tuple_(document_versions.c.created_at, document_versions.c.id) > cursor
            )
        with engine.begin() as conn:
            rows = conn.execute(query).all()
            if not rows:
                break
            if dry_run:
                existing = set(
                    conn.execute(
                        select(processing_jobs.c.idempotency_key).where(
                            processing_jobs.c.blob_id.in_({r.blob_id for r in rows})
                        )
                    ).scalars()
                )
            for r in rows:
                if dry_run:
                    keys = {
                        f"{kind}:{r.sha256.hex()}"
                        for kind, _ in _planned_jobs(
                            registry, mime_type=r.mime_type,
                            document_id=r.document_id, version_number=r.version_number,
                        )
                    } - existing - seen
                    seen |= keys
                    added = len(keys)
                else:
                    added = enqueue_for_version(
                        conn, blob_id=r.blob_id, sha256=r.sha256, mime_type=r.mime_type,
                        document_id=r.document_id, version_number=r.version_number,
                        registry=registry,
                    )
                scanned += 1
                enqueued += added
                skipped += added == 0
        cursor = (rows[-1].created_at, rows[-1].id)
    return BackfillResult(scanned=scanned, enqueued=enqueued, skipped=skipped)


@dataclass(frozen=True)
class ReprocessResult:
    stale: int  # succeeded jobs whose text came from an older processor version
    lost: int  # succeeded jobs whose representation row is missing


def reprocess(
    engine: Engine,
    *,
    dry_run: bool = False,
    registry: dict[str, DocumentProcessor] | None = None,
) -> ReprocessResult:
    """Reset succeeded jobs whose derived text is stale or lost back to
    queued with fresh attempts, reusing the job row (ADR-0014). Queued,
    running and dead jobs are left alone; the old representation keeps
    being served until the new run completes. A dry run only counts."""
    stale = lost = 0
    with engine.begin() as conn:
        for processor in (registry or default_registry()).values():
            rep = (
                (representations.c.blob_id == processing_jobs.c.blob_id)
                & (representations.c.kind == processor.representation)
            )
            succeeded = (processing_jobs.c.kind == processor.kind) & (
                processing_jobs.c.state == "succeeded"
            )
            conditions = {
                "stale": exists().where(
                    rep, representations.c.processor_version != processor.version
                ),
                "lost": ~exists().where(rep),
            }
            counts = {}
            for name, condition in conditions.items():
                if dry_run:
                    counts[name] = conn.execute(
                        select(func.count()).where(succeeded, condition)
                    ).scalar_one()
                else:
                    counts[name] = conn.execute(
                        update(processing_jobs)
                        .where(succeeded, condition)
                        .values(
                            state="queued",
                            attempts=0,
                            run_after=func.now(),
                            finished_at=None,
                            updated_at=func.now(),
                        )
                    ).rowcount
            stale += counts["stale"]
            lost += counts["lost"]
    return ReprocessResult(stale=stale, lost=lost)


# ── worker ─────────────────────────────────────────────────────────────────


class Worker:
    def __init__(
        self,
        engine: Engine,
        store: ContentStore,
        *,
        worker_id: str | None = None,
        registry: dict[str, DocumentProcessor] | None = None,
        lease_seconds: float = LEASE_SECONDS,
        backoff_base: float = BACKOFF_BASE_SECONDS,
        backoff_cap: float = BACKOFF_CAP_SECONDS,
        poll_interval: float = POLL_INTERVAL_SECONDS,
    ):
        self.engine = engine
        self.store = store
        self.worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}:{new_id()}"
        self.registry = registry or default_registry()
        self.lease_seconds = lease_seconds
        self.backoff_base = backoff_base
        self.backoff_cap = backoff_cap
        self.poll_interval = poll_interval

    def run_once(self) -> str | None:
        """Claim and run one due job. Returns None when no job was due,
        otherwise the outcome: succeeded | queued (retry) | dead | lost."""
        job = claim(self.engine, self.worker_id, self.lease_seconds)
        if job is None:
            return None
        try:
            processor = self.registry.get(job.kind)
            if processor is None:
                raise LookupError(f"no processor registered for job kind {job.kind!r}")
            text = processor.process(self._read(job.blob_id), job.payload.get("mime_type", ""))
            completed = complete(
                self.engine, job,
                representation=processor.representation, text=text,
                processor_version=processor.version,
            )
        except Exception as exc:
            outcome = fail(
                self.engine, job, f"{type(exc).__name__}: {exc}",
                backoff_base=self.backoff_base, backoff_cap=self.backoff_cap,
            ) or "lost"
            log.warning(
                "job %s (%s) attempt %d/%d failed -> %s: %s",
                job.id, job.kind, job.attempts, job.max_attempts, outcome, exc,
            )
            return outcome
        if not completed:
            log.warning("job %s lease lost before completion; result discarded", job.id)
            return "lost"
        log.info("job %s (%s) succeeded", job.id, job.kind)
        return "succeeded"

    def drain(self) -> int:
        """Run jobs until none is due. Returns how many were attempted."""
        count = 0
        while self.run_once() is not None:
            count += 1
        return count

    def run_forever(self) -> None:
        while True:
            try:
                due = self.run_once() is not None
            except OperationalError as exc:
                # Database unreachable: job state is safe in PostgreSQL (an
                # interrupted claim's lease simply expires); wait and retry.
                log.warning("database error, retrying after %ss: %s", self.poll_interval, exc)
                due = False
            if not due:
                time.sleep(self.poll_interval)

    def _read(self, blob_id: uuid.UUID) -> bytes:
        with self.engine.connect() as conn:
            key = conn.execute(
                select(blobs.c.storage_key).where(blobs.c.id == blob_id)
            ).scalar_one()
        with self.store.open(key) as handle:
            return handle.read()


# ── read side (for the API) ────────────────────────────────────────────────


class ProcessingService:
    def __init__(self, engine: Engine, registry: dict[str, DocumentProcessor] | None = None):
        self.engine = engine
        self.registry = registry or default_registry()

    def text_status(self, sha256: bytes, mime_type: str) -> dict:
        """Extracted-text status for one version's content. Result `state`:
        unsupported | not_scheduled | queued | running | dead | ready."""
        processor = self.registry.get("extract_text")
        if processor is None or not processor.supports(mime_type):
            return {"state": "unsupported"}
        with self.engine.connect() as conn:
            # Job first, representation second: complete() commits both at
            # once, so a job read as queued/running may have finished by the
            # second read (fine, we return ready), but never the reverse.
            job = conn.execute(
                select(processing_jobs.c.state, processing_jobs.c.attempts).where(
                    processing_jobs.c.idempotency_key == f"{processor.kind}:{sha256.hex()}"
                )
            ).first()
            rep = conn.execute(
                select(representations.c.text, representations.c.processor_version)
                .select_from(representations.join(blobs, representations.c.blob_id == blobs.c.id))
                .where(
                    blobs.c.sha256 == sha256,
                    representations.c.kind == processor.representation,
                )
            ).first()
        if rep is not None:
            return {"state": "ready", "text": rep.text, "processor_version": rep.processor_version}
        if job is None:
            return {"state": "not_scheduled"}
        return {"state": job.state, "attempts": job.attempts}
