"""V0.5a processing invariants (ADR-0011): transactional + idempotent enqueue,
no double claims, crash safety, dead-lettering, fencing, idempotent results,
text extraction, and the read endpoint. DB tests skip without PostgreSQL.
"""

import io
import threading
from collections import Counter

import pytest
from sqlalchemy import func, select, text, update
from synthetic_pdf import make_pdf

from archivum.db.tables import blobs, processing_jobs, representations
from archivum.identity import ROOT_ENTRY_ID
from archivum.processing import Worker, claim, complete, fail, requeue_dead
from archivum.processing.processors import ExtractText

PDF_TEXT = "SYNTHETIC SITE PLAN - fictional municipality of Exempla"


# ── extraction (no database) ──────────────────────────────────────────────


def test_pdf_text_layer_is_extracted():
    assert ExtractText().process(make_pdf(PDF_TEXT), "application/pdf") == PDF_TEXT


def test_pdf_without_text_layer_yields_empty_text():
    assert ExtractText().process(make_pdf(None), "application/pdf") == ""


def test_non_utf8_text_does_not_crash():
    result = ExtractText().process(b"caf\xe9 \xff ok", "text/plain")
    assert result.endswith(" ok") and "�" in result


def test_nul_bytes_are_stripped():
    assert ExtractText().process(b"a\x00b", "text/plain") == "ab"


def test_lone_surrogates_are_replaced():
    class Surrogates(ExtractText):
        @staticmethod
        def _pdf_text(data):
            return "bad " + chr(0xD800) + " map"

    result = Surrogates().process(b"%PDF", "application/pdf")
    result.encode("utf-8")  # must be encodable for the database driver
    assert result.startswith("bad ") and result.endswith(" map")


def test_supports_is_case_and_parameter_insensitive():
    p = ExtractText()
    assert p.supports("Text/Plain; charset=utf-8")
    assert p.supports("application/pdf")
    assert not p.supports("application/octet-stream")
    assert not p.supports("image/tiff")


# ── helpers ───────────────────────────────────────────────────────────────


def _ingest(svc, actor, data: bytes, mime: str, title: str):
    return svc.ingest_document(actor, ROOT_ENTRY_ID, io.BytesIO(data), title, mime)


def _jobs(engine):
    with engine.connect() as conn:
        return conn.execute(select(processing_jobs).order_by(processing_jobs.c.id)).all()


def _rep_count(engine) -> int:
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(representations)).scalar_one()


def _expire_leases(engine):
    with engine.begin() as conn:
        conn.execute(
            update(processing_jobs)
            .where(processing_jobs.c.state == "running")
            .values(lease_expires_at=func.now() - text("interval '1 second'"))
        )


def _worker(svc, **kw):
    return Worker(svc.engine, svc.store, backoff_base=0.01, backoff_cap=0.05, **kw)


# ── enqueue ───────────────────────────────────────────────────────────────


def test_ingest_enqueues_one_job_for_supported_types(svc, actor):
    _ingest(svc, actor, b"synthetic text", "text/plain", "a.txt")
    _ingest(svc, actor, make_pdf(PDF_TEXT), "application/pdf", "b.pdf")
    jobs = _jobs(svc.engine)
    assert len(jobs) == 2
    assert {j.kind for j in jobs} == {"extract_text"}
    assert {j.state for j in jobs} == {"queued"}


def test_job_payload_records_triggering_version(svc, actor):
    doc = _ingest(svc, actor, b"payload v1", "text/plain; charset=utf-8", "p.txt")
    svc.create_version(actor, doc, io.BytesIO(make_pdf(PDF_TEXT)), mime_type="application/pdf")
    payloads = [j.payload for j in _jobs(svc.engine)]
    assert payloads == [
        {"document_id": str(doc), "version_number": 1, "mime_type": "text/plain; charset=utf-8"},
        {"document_id": str(doc), "version_number": 2, "mime_type": "application/pdf"},
    ]


def test_unsupported_mime_enqueues_nothing(svc, actor):
    _ingest(svc, actor, b"\x00\x01binary", "application/octet-stream", "c.bin")
    assert _jobs(svc.engine) == []


def test_enqueue_rolls_back_with_failed_ingest(svc, actor, monkeypatch):
    import archivum.repository as repository

    def boom(*args, **kwargs):
        raise RuntimeError("audit write failed")

    monkeypatch.setattr(repository, "record_event", boom)
    with pytest.raises(RuntimeError):
        _ingest(svc, actor, b"never committed", "text/plain", "d.txt")
    assert _jobs(svc.engine) == []
    with svc.engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM documents")).scalar_one() == 0


def test_identical_bytes_give_one_job_and_one_representation(svc, actor):
    _ingest(svc, actor, b"shared synthetic bytes", "text/plain", "e1.txt")
    _ingest(svc, actor, b"shared synthetic bytes", "text/plain", "e2.txt")
    assert len(_jobs(svc.engine)) == 1
    _worker(svc).drain()
    assert _rep_count(svc.engine) == 1


def test_new_version_enqueues_and_restore_is_idempotent(svc, actor):
    doc = _ingest(svc, actor, b"v1 synthetic", "text/plain", "f.txt")
    svc.create_version(actor, doc, io.BytesIO(b"v2 synthetic"), mime_type="text/plain")
    assert len(_jobs(svc.engine)) == 2
    svc.restore_version(actor, doc, 1)
    assert len(_jobs(svc.engine)) == 2


# ── worker semantics ──────────────────────────────────────────────────────


def test_concurrent_workers_never_double_process(svc, actor):
    contents = [f"synthetic doc {i}".encode() for i in range(20)]
    for i, data in enumerate(contents):
        _ingest(svc, actor, data, "text/plain", f"g{i}.txt")

    seen = Counter()
    lock = threading.Lock()

    class Counting(ExtractText):
        def process(self, data, mime_type):
            with lock:
                seen[data] += 1
            return super().process(data, mime_type)

    workers = [_worker(svc, registry={"extract_text": Counting()}) for _ in range(4)]
    threads = [threading.Thread(target=w.drain) for w in workers]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert seen == Counter(contents)  # every content exactly once
    jobs = _jobs(svc.engine)
    assert {j.state for j in jobs} == {"succeeded"}
    assert {j.attempts for j in jobs} == {1}
    assert _rep_count(svc.engine) == 20


def test_killed_worker_loses_nothing(svc, actor):
    _ingest(svc, actor, b"crash synthetic", "text/plain", "h.txt")
    abandoned = claim(svc.engine, "doomed-worker")  # claimed, then "killed"
    assert abandoned is not None
    assert _worker(svc).run_once() is None  # lease still valid: not reclaimable
    _expire_leases(svc.engine)
    assert _worker(svc).run_once() == "succeeded"
    (job,) = _jobs(svc.engine)
    assert job.state == "succeeded" and job.attempts == 2
    assert _rep_count(svc.engine) == 1


def test_poison_job_dead_letters_with_growing_backoff(svc, actor):
    _ingest(svc, actor, b"poison synthetic", "text/plain", "i.txt")

    class Poison(ExtractText):
        def process(self, data, mime_type):
            raise ValueError("synthetic processor failure")

    worker = Worker(
        svc.engine, svc.store, registry={"extract_text": Poison()},
        backoff_base=10, backoff_cap=10_000,
    )
    delays, outcomes = [], []
    while True:
        outcome = worker.run_once()
        outcomes.append(outcome)
        if outcome == "dead":
            break
        with svc.engine.begin() as conn:
            delays.append(
                conn.execute(
                    select(func.extract("epoch", processing_jobs.c.run_after - func.now()))
                ).scalar_one()
            )
            conn.execute(update(processing_jobs).values(run_after=func.now()))
    assert outcomes == ["queued"] * 4 + ["dead"]
    assert all(later > earlier for earlier, later in zip(delays, delays[1:], strict=False))
    (job,) = _jobs(svc.engine)
    assert job.attempts == job.max_attempts == 5
    assert "synthetic processor failure" in job.last_error
    assert _rep_count(svc.engine) == 0


def test_job_dying_on_final_attempt_is_dead_lettered(svc, actor):
    _ingest(svc, actor, b"final-attempt crash", "text/plain", "j.txt")
    with svc.engine.begin() as conn:
        conn.execute(update(processing_jobs).values(max_attempts=1))
    assert claim(svc.engine, "doomed-worker") is not None
    _expire_leases(svc.engine)
    assert _worker(svc).run_once() is None
    (job,) = _jobs(svc.engine)
    assert job.state == "dead" and "final attempt" in job.last_error


def test_claim_skips_past_dead_lettered_job_to_next(svc, actor):
    _ingest(svc, actor, b"crashes on final attempt", "text/plain", "q1.txt")
    _ingest(svc, actor, b"healthy synthetic", "text/plain", "q2.txt")
    first, second = _jobs(svc.engine)
    with svc.engine.begin() as conn:
        conn.execute(update(processing_jobs).values(max_attempts=1))
    assert claim(svc.engine, "doomed-worker").id == first.id
    _expire_leases(svc.engine)
    assert _worker(svc).run_once() == "succeeded"  # dead-letters first, runs second
    states = {j.id: j.state for j in _jobs(svc.engine)}
    assert states == {first.id: "dead", second.id: "succeeded"}


def test_failure_while_saving_result_goes_through_retry(svc, actor, monkeypatch):
    import archivum.processing as processing

    def broken_complete(*args, **kwargs):
        raise RuntimeError("synthetic write failure")

    monkeypatch.setattr(processing, "complete", broken_complete)
    _ingest(svc, actor, b"save fails", "text/plain", "r.txt")
    assert _worker(svc).run_once() == "queued"
    (job,) = _jobs(svc.engine)
    assert job.state == "queued" and "synthetic write failure" in job.last_error


def test_forced_retry_is_idempotent(svc, actor):
    _ingest(svc, actor, b"retry synthetic", "text/plain", "k.txt")
    worker = _worker(svc)
    assert worker.run_once() == "succeeded"
    with svc.engine.connect() as conn:
        first = conn.execute(select(representations.c.text)).scalar_one()
    with svc.engine.begin() as conn:
        conn.execute(update(processing_jobs).values(state="queued", finished_at=None))
    assert worker.run_once() == "succeeded"
    with svc.engine.connect() as conn:
        rows = conn.execute(select(representations.c.text)).scalars().all()
    assert rows == [first]


def test_stale_worker_cannot_complete_after_reclaim(svc, actor):
    _ingest(svc, actor, b"fencing synthetic", "text/plain", "l.txt")
    stale = claim(svc.engine, "worker-a")
    _expire_leases(svc.engine)
    fresh = claim(svc.engine, "worker-b")
    assert fresh is not None and fresh.id == stale.id

    assert not complete(
        svc.engine, stale, representation="text", text="stale result", processor_version="1"
    )
    (job,) = _jobs(svc.engine)
    assert job.state == "running" and job.locked_by == "worker-b"
    assert _rep_count(svc.engine) == 0

    assert complete(
        svc.engine, fresh, representation="text", text="fresh result", processor_version="1"
    )
    with svc.engine.connect() as conn:
        assert conn.execute(select(representations.c.text)).scalar_one() == "fresh result"


def test_stale_worker_cannot_fail_after_reclaim(svc, actor):
    _ingest(svc, actor, b"fail fencing synthetic", "text/plain", "s.txt")
    stale = claim(svc.engine, "worker-a")
    _expire_leases(svc.engine)
    claim(svc.engine, "worker-b")
    assert fail(svc.engine, stale, "stale failure") is None
    (job,) = _jobs(svc.engine)
    assert job.state == "running" and job.locked_by == "worker-b" and job.last_error is None


def test_requeue_dead_makes_job_claimable(svc, actor):
    _ingest(svc, actor, b"requeue synthetic", "text/plain", "m.txt")
    with svc.engine.begin() as conn:
        conn.execute(update(processing_jobs).values(state="dead", attempts=5))
    (job,) = _jobs(svc.engine)
    assert _worker(svc).run_once() is None
    assert requeue_dead(svc.engine, job.id)
    assert not requeue_dead(svc.engine, job.id)  # no longer dead
    assert _worker(svc).run_once() == "succeeded"


def test_missing_blob_bytes_fail_rather_than_crash(svc, actor):
    _ingest(svc, actor, b"vanishing synthetic", "text/plain", "n.txt")
    with svc.engine.connect() as conn:
        key = conn.execute(select(blobs.c.storage_key)).scalar_one()
    svc.store.delete(key)
    assert _worker(svc).run_once() == "queued"


# ── HTTP read endpoint ────────────────────────────────────────────────────


@pytest.fixture
def api(clean_db, store):
    from fastapi.testclient import TestClient

    from archivum.api import create_app

    app = create_app(engine=clean_db, store=store, max_upload_bytes=1024 * 1024)
    with TestClient(app) as client:
        client.headers.update({"X-Archivum-Actor": "api-tester"})
        yield client


def _api_ingest(api, name, data, mime):
    r = api.post(
        "/api/v1/documents",
        files={"file": (name, io.BytesIO(data), mime)},
        data={"parent_id": str(ROOT_ENTRY_ID)},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_text_endpoint_pending_then_ready(api, clean_db, store):
    doc = _api_ingest(api, "plan.pdf", make_pdf(PDF_TEXT), "application/pdf")
    url = f"/api/v1/documents/{doc}/versions/1/text"

    r = api.get(url)
    assert r.status_code == 202
    assert r.json() == {"state": "queued", "attempts": 0}

    claim(clean_db, "busy-worker")
    r = api.get(url)
    assert r.status_code == 202
    assert r.json() == {"state": "running", "attempts": 1}

    _expire_leases(clean_db)
    assert Worker(clean_db, store).drain() == 1
    r = api.get(url)
    assert r.status_code == 200
    assert r.json() == {"version_number": 1, "processor_version": "1", "text": PDF_TEXT}
    assert r.headers["etag"].endswith('-1"')
    assert "storage_key" not in r.text and "blob_id" not in r.text


def test_text_endpoint_dead_is_409(api, clean_db):
    doc = _api_ingest(api, "bad.pdf", b"%PDF not really a pdf", "application/pdf")
    with clean_db.begin() as conn:
        conn.execute(update(processing_jobs).values(state="dead", attempts=5))
    r = api.get(f"/api/v1/documents/{doc}/versions/1/text")
    assert r.status_code == 409
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["code"] == "text_extraction_failed"


def test_text_endpoint_404s(api, clean_db):
    binary = _api_ingest(api, "scan.bin", b"\x00\x01", "application/octet-stream")
    r = api.get(f"/api/v1/documents/{binary}/versions/1/text")
    assert r.status_code == 404 and r.json()["code"] == "text_unsupported"

    plain = _api_ingest(api, "old.txt", b"pre-V0.5a synthetic", "text/plain")
    with clean_db.begin() as conn:
        conn.execute(text("DELETE FROM processing_jobs"))  # as if stored before V0.5a
    r = api.get(f"/api/v1/documents/{plain}/versions/1/text")
    assert r.status_code == 404 and r.json()["code"] == "text_not_available"

    r = api.get(f"/api/v1/documents/{plain}/versions/9/text")
    assert r.status_code == 404 and r.json()["code"] == "version_not_found"
    r = api.get("/api/v1/documents/00000000-0000-0000-0000-000000000000/versions/1/text")
    assert r.status_code == 404 and r.json()["code"] == "document_not_found"
