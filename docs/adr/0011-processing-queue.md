# ADR-0011: Processing queue semantics — leases, fenced completion, per-content idempotency

**Status:** Accepted — 2026-12-01

## Context

V0.5a adds background processing (spec: `docs/specs/v0.5a-async-processing.md`).
ADR-0002 already chose a PostgreSQL jobs table claimed with `FOR UPDATE SKIP
LOCKED` over a broker. This ADR records the semantics on top of that table.
The bar is the roadmap's: a killed worker loses nothing, a poison job
dead-letters, and processors are idempotent under forced retry.

## Decisions

1. **Enqueue in the caller's transaction.** `enqueue(conn, ...)` takes the
   repository's Connection, like `record_event` (ADR-0004). A job exists if
   and only if the version that warrants it committed. Ingest, new version
   and restore each enqueue every registered processor that supports the
   version's MIME type.
2. **Idempotency per content, not per version.** The key is
   `<kind>:<sha256>`, enforced by a unique constraint, and enqueue is
   `ON CONFLICT DO NOTHING`. Identical bytes shared by many documents or
   versions are processed once. Results live in `representations`, keyed by
   (blob, kind). Known edge: the same bytes first stored under a MIME type
   whose job dead-letters (e.g. a corrupt "PDF") keep that outcome if later
   stored as a different supported type. Rare, and `requeue_dead` recovers it.
3. **Claim is a short transaction; processing holds no transaction.**
   Claim selects one due queued job, or one running job whose lease has
   expired, using `SKIP LOCKED`. It sets `state=running`, `attempts+1`,
   `locked_by`, and `lease_expires_at = now() + lease`, then commits. Long
   processing never holds row locks or an open transaction.
4. **Attempts count at claim.** A job that crashes its worker every time
   still consumes attempts. When an expired lease belongs to the final
   attempt, the next claim dead-letters the job instead of running it again.
5. **Completion and failure are fenced** on (`id`, `state='running'`,
   `locked_by`, `attempts`). A worker whose lease was reclaimed matches zero
   rows: its result is discarded and nothing changes. Success writes the
   representation and marks the job succeeded in one transaction.
6. **Retry with exponential backoff plus jitter.** The delay is
   `min(cap, base × 2^(attempts−1)) × U(0.75, 1.0)`, so delays strictly grow
   until the cap. Defaults: base 10 s, cap 10 min, 5 attempts, lease 5 min.
   Exhausted attempts go to `dead`, with `last_error` kept.
   `requeue_dead` grants a fresh set of attempts.
7. **States are queued | running | succeeded | dead.** There is no `failed`
   state: a retryable failure is `queued` with a later `run_after`. A CHECK
   ties the lease columns to `running`.
8. **Database clock only.** Every timestamp comparison uses `now()`, so
   worker clock skew cannot reclaim live leases.
9. **No audit events for job lifecycle.** Jobs are operational state;
   audit records business events, i.e. who did what to which object
   (ADR-0004). Extraction changes no canonical state.
10. **Processors are pure.** `process(bytes, mime) -> text` never touches
    the database or the store, which makes idempotency structural. A
    processor `version` is stored with each representation, ready for
    future reprocessing.

## Consequences

- No lease heartbeat: a job that outlives its lease can run twice
  concurrently. That is harmless, because results are idempotent and only
  the current lease holder can complete. Heartbeats arrive only if real
  processors need long leases.
- Content stored before V0.5a has no job until it is restored or re-added.
  The text endpoint reports `text_not_available`, and so does a succeeded
  job whose derived row was lost. Nothing regenerates either automatically
  yet; a backfill/reprocess command is a later, explicit addition.
- `GET /documents/{id}/versions/{n}/text` joins the permanent contract
  (ADR-0010):
  - 200 with the text, and an ETag of `"<sha256>-<processor_version>"`;
  - 202 with `{state, attempts}` while pending;
  - 409 `text_extraction_failed` when dead;
  - 404 `text_unsupported` or `text_not_available`.
- Queue throughput is bounded by row locking (ADR-0002), far beyond this
  project's needs.
