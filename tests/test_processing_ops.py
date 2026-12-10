"""Operator commands for the processing queue (specs:
docs/specs/v0.5a-ops-backfill-dead-jobs.md, docs/specs/v0.5a-ops-reprocess.md;
ADR-0012, ADR-0014): backfill, job listing, dead-job requeue, and
reprocessing — as services and through the `jobs` CLI.
DB tests skip without PostgreSQL.
"""

import io
import uuid

import pytest
from sqlalchemy import delete, func, select, update

from archivum.cli import main
from archivum.db.tables import processing_jobs, representations
from archivum.identity import ROOT_ENTRY_ID
from archivum.processing import (
    ReprocessResult,
    Worker,
    backfill,
    claim,
    enqueue,
    list_jobs,
    reprocess,
    requeue_all_dead,
)
from archivum.processing.processors import ExtractText


def _ingest(svc, actor, data: bytes, mime: str, title: str):
    return svc.ingest_document(actor, ROOT_ENTRY_ID, io.BytesIO(data), title, mime)


def _forget_jobs(engine):
    """Simulate content stored before V0.5a: versions exist, jobs do not."""
    with engine.begin() as conn:
        conn.execute(delete(processing_jobs))


def _jobs(engine):
    with engine.connect() as conn:
        return conn.execute(select(processing_jobs).order_by(processing_jobs.c.id)).all()


def _mark(engine, job_id, state):
    values = {"state": state, "updated_at": func.now()}  # as every real transition does
    if state in ("succeeded", "dead"):
        values["finished_at"] = func.now()
    with engine.begin() as conn:
        conn.execute(update(processing_jobs).where(processing_jobs.c.id == job_id).values(**values))


# ── enqueue return value (regression: it always returned False) ──────────


def test_enqueue_reports_whether_it_scheduled(svc, actor):
    _ingest(svc, actor, b"enqueue synthetic", "text/plain", "e.txt")
    [job] = _jobs(svc.engine)
    with svc.engine.begin() as conn:
        assert enqueue(conn, kind="probe", blob_id=job.blob_id, sha256=b"\x01", payload={})
        assert not enqueue(conn, kind="probe", blob_id=job.blob_id, sha256=b"\x01", payload={})


# ── backfill ──────────────────────────────────────────────────────────────


def test_backfill_enqueues_supported_content_and_worker_extracts(svc, actor):
    _ingest(svc, actor, b"old text synthetic", "text/plain", "a.txt")
    _ingest(svc, actor, b"old binary synthetic", "application/octet-stream", "b.bin")
    _forget_jobs(svc.engine)

    result = backfill(svc.engine)

    assert (result.scanned, result.enqueued, result.skipped) == (2, 1, 1)
    [job] = _jobs(svc.engine)
    assert job.state == "queued" and job.kind == "extract_text"
    Worker(svc.engine, svc.store).drain()
    with svc.engine.connect() as conn:
        assert conn.execute(select(representations.c.text)).scalar_one() == "old text synthetic"


def test_backfill_is_idempotent_and_leaves_existing_jobs_alone(svc, actor):
    _ingest(svc, actor, b"queued synthetic", "text/plain", "q.txt")
    _ingest(svc, actor, b"succeeded synthetic", "text/plain", "s.txt")
    _ingest(svc, actor, b"dead synthetic", "text/plain", "d.txt")
    jobs = _jobs(svc.engine)
    _mark(svc.engine, jobs[1].id, "succeeded")
    _mark(svc.engine, jobs[2].id, "dead")
    before = _jobs(svc.engine)

    first = backfill(svc.engine)
    second = backfill(svc.engine)

    assert (first.enqueued, first.skipped) == (0, 3)
    assert second.enqueued == 0
    assert _jobs(svc.engine) == before


def test_shared_content_gets_one_job_naming_oldest_version(svc, actor):
    first = _ingest(svc, actor, b"shared synthetic", "text/plain", "one.txt")
    _ingest(svc, actor, b"shared synthetic", "text/plain", "two.txt")
    _forget_jobs(svc.engine)

    result = backfill(svc.engine)

    assert (result.scanned, result.enqueued, result.skipped) == (2, 1, 1)
    [job] = _jobs(svc.engine)
    assert job.payload["document_id"] == str(first)
    assert job.payload["version_number"] == 1


def test_dry_run_predicts_real_run_and_writes_nothing(svc, actor):
    _ingest(svc, actor, b"dry one synthetic", "text/plain", "1.txt")
    _ingest(svc, actor, b"dry one synthetic", "text/plain", "1-copy.txt")
    _ingest(svc, actor, b"dry two synthetic", "text/plain", "2.txt")
    kept_doc = _ingest(svc, actor, b"dry kept synthetic", "text/plain", "3.txt")
    with svc.engine.begin() as conn:
        conn.execute(
            delete(processing_jobs).where(
                processing_jobs.c.payload["document_id"].astext != str(kept_doc)
            )
        )
    [kept] = _jobs(svc.engine)

    # batch_size=1: the shared content's two versions land in different
    # batches, so the dry run must carry what it would insert across batches
    dry = backfill(svc.engine, dry_run=True, batch_size=1)
    assert _jobs(svc.engine) == [kept]
    real = backfill(svc.engine, batch_size=1)

    assert dry == real
    assert (real.scanned, real.enqueued, real.skipped) == (4, 2, 2)


def test_backfill_batches_scan_every_version_once(svc, actor):
    doc = _ingest(svc, actor, b"v1 synthetic", "text/plain", "doc.txt")
    for n in range(2, 5):
        data = io.BytesIO(f"v{n} synthetic".encode())
        svc.create_version(actor, doc, data, mime_type="text/plain")
    _ingest(svc, actor, b"other synthetic", "text/plain", "other.txt")
    _forget_jobs(svc.engine)

    result = backfill(svc.engine, batch_size=2)

    assert (result.scanned, result.enqueued, result.skipped) == (5, 5, 0)
    assert len(_jobs(svc.engine)) == 5


def test_backfill_rejects_nonpositive_batch_size(svc):
    with pytest.raises(ValueError):
        backfill(svc.engine, batch_size=0)


# ── list / requeue ────────────────────────────────────────────────────────


def test_list_jobs_filters_limits_and_orders_newest_first(svc, actor):
    for n in range(3):
        _ingest(svc, actor, f"list {n} synthetic".encode(), "text/plain", f"{n}.txt")
    a, b, c = _jobs(svc.engine)
    _mark(svc.engine, b.id, "dead")
    _mark(svc.engine, a.id, "dead")  # updated later than b

    dead = list_jobs(svc.engine, state="dead")
    assert [j["id"] for j in dead] == [a.id, b.id]
    assert set(dead[0]) == {
        "id", "kind", "state", "attempts", "max_attempts", "updated_at", "last_error"
    }
    assert [j["id"] for j in list_jobs(svc.engine, limit=1)] == [a.id]
    assert len(list_jobs(svc.engine)) == 3


def test_requeue_all_dead_only_touches_dead_jobs(svc, actor):
    for n in range(3):
        _ingest(svc, actor, f"rq {n} synthetic".encode(), "text/plain", f"{n}.txt")
    a, b, c = _jobs(svc.engine)
    _mark(svc.engine, a.id, "dead")
    _mark(svc.engine, b.id, "dead")
    _mark(svc.engine, c.id, "succeeded")

    assert requeue_all_dead(svc.engine) == 2
    states = {j.id: j.state for j in _jobs(svc.engine)}
    assert states == {a.id: "queued", b.id: "queued", c.id: "succeeded"}
    assert requeue_all_dead(svc.engine) == 0


# ── CLI ───────────────────────────────────────────────────────────────────


def test_cli_backfill_and_dry_run(svc, actor, capsys):
    _ingest(svc, actor, b"cli backfill synthetic", "text/plain", "c.txt")
    _forget_jobs(svc.engine)

    assert main(["jobs", "backfill", "--dry-run"]) == 0
    assert "would enqueue: 1" in capsys.readouterr().out
    assert _jobs(svc.engine) == []

    assert main(["jobs", "backfill"]) == 0
    assert "enqueued: 1" in capsys.readouterr().out
    assert len(_jobs(svc.engine)) == 1


def test_cli_list_shows_jobs(svc, actor, capsys):
    _ingest(svc, actor, b"cli list synthetic", "text/plain", "l.txt")
    [job] = _jobs(svc.engine)
    with svc.engine.begin() as conn:
        conn.execute(
            update(processing_jobs)
            .where(processing_jobs.c.id == job.id)
            .values(state="dead", finished_at=func.now(), last_error="ValueError: synthetic")
        )

    assert main(["jobs", "list", "--state", "dead"]) == 0
    out = capsys.readouterr().out
    assert str(job.id) in out and "dead" in out and "ValueError: synthetic" in out

    assert main(["jobs", "list", "--state", "queued"]) == 0
    assert "no jobs" in capsys.readouterr().out


def test_cli_requeue_exit_codes(svc, actor, capsys):
    _ingest(svc, actor, b"cli requeue synthetic", "text/plain", "r.txt")
    [job] = _jobs(svc.engine)
    _mark(svc.engine, job.id, "dead")

    assert main(["jobs", "requeue", str(job.id)]) == 0
    assert _jobs(svc.engine)[0].state == "queued"
    assert main(["jobs", "requeue", str(job.id)]) == 1  # no longer dead
    assert main(["jobs", "requeue", str(uuid.uuid4())]) == 1  # unknown
    capsys.readouterr()

    _mark(svc.engine, job.id, "dead")
    assert main(["jobs", "requeue", "--all-dead"]) == 0
    assert "requeued: 1" in capsys.readouterr().out
    assert main(["jobs", "requeue", "--all-dead"]) == 1  # nothing dead

    for bad in (["jobs", "requeue", "not-a-uuid"], ["jobs", "requeue"],
                ["jobs", "requeue", str(job.id), "--all-dead"],
                ["jobs", "list", "--limit", "0"]):
        with pytest.raises(SystemExit) as exc:
            main(bad)
        assert exc.value.code == 2


# ── reprocess ─────────────────────────────────────────────────────────────


class ExtractTextV2(ExtractText):
    version = "2"


V2 = {"extract_text": ExtractTextV2()}


def _drain(svc, registry=None):
    return Worker(svc.engine, svc.store, registry=registry).drain()


def _reps(engine):
    with engine.connect() as conn:
        rows = conn.execute(select(representations.c.blob_id, representations.c.processor_version))
        return dict(rows.all())


def _drop_rep(engine, blob_id):
    with engine.begin() as conn:
        conn.execute(delete(representations).where(representations.c.blob_id == blob_id))


def test_reprocess_resets_stale_content_and_worker_regenerates(svc, actor):
    _ingest(svc, actor, b"stale synthetic", "text/plain", "s.txt")
    _drain(svc)

    result = reprocess(svc.engine, registry=V2)

    assert (result.stale, result.lost) == (1, 0)
    [job] = _jobs(svc.engine)
    assert (job.state, job.attempts, job.finished_at) == ("queued", 0, None)
    _drain(svc, V2)
    assert list(_reps(svc.engine).values()) == ["2"]


def test_reprocess_resets_lost_content_and_worker_regenerates(svc, actor):
    _ingest(svc, actor, b"lost synthetic", "text/plain", "l.txt")
    _drain(svc)
    [job] = _jobs(svc.engine)
    _drop_rep(svc.engine, job.blob_id)

    result = reprocess(svc.engine)

    assert (result.stale, result.lost) == (0, 1)
    _drain(svc)
    assert _reps(svc.engine) == {job.blob_id: "1"}


def test_reprocess_leaves_current_and_unfinished_jobs_alone(svc, actor):
    for n in range(4):
        _ingest(svc, actor, f"alone {n} synthetic".encode(), "text/plain", f"{n}.txt")
    _drain(svc)
    before = _jobs(svc.engine)

    # all succeeded at the current version: nothing to do
    assert reprocess(svc.engine, dry_run=True) == ReprocessResult(stale=0, lost=0)
    assert reprocess(svc.engine) == ReprocessResult(stale=0, lost=0)
    assert _jobs(svc.engine) == before

    a, b, c, d = before
    _mark(svc.engine, b.id, "queued")
    assert claim(svc.engine, "busy-worker").id == b.id  # b is now running
    _mark(svc.engine, c.id, "queued")
    _mark(svc.engine, d.id, "dead")
    with svc.engine.begin() as conn:
        conn.execute(delete(representations))  # every job is now stale *and* lost
    unfinished = _jobs(svc.engine)[1:]

    result = reprocess(svc.engine, registry=V2)

    assert (result.stale, result.lost) == (0, 1)  # only a, which had succeeded
    after = _jobs(svc.engine)
    assert after[0].state == "queued"
    assert after[1:] == unfinished


def test_reprocess_is_idempotent(svc, actor):
    _ingest(svc, actor, b"twice synthetic", "text/plain", "t.txt")
    _drain(svc)
    assert reprocess(svc.engine, registry=V2).stale == 1
    again = reprocess(svc.engine, registry=V2)
    assert (again.stale, again.lost) == (0, 0)


def test_reprocess_dry_run_predicts_real_run_and_writes_nothing(svc, actor):
    for n in range(3):
        _ingest(svc, actor, f"dry {n} synthetic".encode(), "text/plain", f"{n}.txt")
    _drain(svc)
    _drop_rep(svc.engine, _jobs(svc.engine)[0].blob_id)
    before = _jobs(svc.engine)

    dry = reprocess(svc.engine, registry=V2, dry_run=True)
    assert _jobs(svc.engine) == before
    real = reprocess(svc.engine, registry=V2)

    assert dry == real
    assert (real.stale, real.lost) == (2, 1)


@pytest.fixture
def api(clean_db, store):
    from fastapi.testclient import TestClient

    from archivum.api import create_app

    app = create_app(engine=clean_db, store=store, max_upload_bytes=1024 * 1024)
    with TestClient(app) as client:
        client.headers.update({"X-Archivum-Actor": "api-tester"})
        yield client


def test_old_text_is_served_while_reprocess_is_pending(api, clean_db, store):
    ids = []
    for name in ("stale.txt", "lost.txt"):
        r = api.post(
            "/api/v1/documents",
            files={"file": (name, io.BytesIO(f"{name} synthetic".encode()), "text/plain")},
            data={"parent_id": str(ROOT_ENTRY_ID)},
        )
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    Worker(clean_db, store).drain()
    stale_doc, lost_doc = ids
    [lost_job] = [j for j in _jobs(clean_db) if j.payload["document_id"] == lost_doc]
    _drop_rep(clean_db, lost_job.blob_id)

    assert reprocess(clean_db, registry=V2) == ReprocessResult(stale=1, lost=1)

    r = api.get(f"/api/v1/documents/{stale_doc}/versions/1/text")
    assert r.status_code == 200
    assert r.json()["text"] == "stale.txt synthetic"
    assert r.headers["etag"].endswith('-1"')
    # lost text was a 404 before reprocess; now it is pending like any new job
    r = api.get(f"/api/v1/documents/{lost_doc}/versions/1/text")
    assert r.status_code == 202
    assert r.json() == {"state": "queued", "attempts": 0}


def test_cli_reprocess(svc, actor, capsys):
    _ingest(svc, actor, b"cli reprocess synthetic", "text/plain", "c.txt")
    _drain(svc)
    [job] = _jobs(svc.engine)
    _drop_rep(svc.engine, job.blob_id)

    assert main(["jobs", "reprocess", "--dry-run"]) == 0
    assert "would reset: 0 stale, 1 lost" in capsys.readouterr().out
    assert _jobs(svc.engine)[0].state == "succeeded"

    assert main(["jobs", "reprocess"]) == 0
    assert "reset: 0 stale, 1 lost" in capsys.readouterr().out
    assert _jobs(svc.engine)[0].state == "queued"

    assert main(["jobs", "reprocess"]) == 0  # nothing to reset is still exit 0
    assert "reset: 0 stale, 0 lost" in capsys.readouterr().out
