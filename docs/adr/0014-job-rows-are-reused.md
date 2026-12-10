# ADR-0014: A job row is reused when its content is re-run

**Status:** Accepted — 2026-12-10. Amends ADR-0011 §2.

## Context

ADR-0011 gives each piece of content one job per processor kind
(`idempotency_key = <kind>:<sha256>`, unique). Enqueue does nothing when that
key exists. Once a job has succeeded, nothing could re-run that content.
That left two gaps: text produced by an older processor version, and text
whose `representations` row was lost (derived state, so losing it should
cost only recomputation). V0.6 search indexes this text, so it has to be
regenerable (spec: `docs/specs/v0.5a-ops-reprocess.md`).

`requeue_dead` already reset a dead job row in place. The question was
whether re-running succeeded content should do the same, or create a new
row per processor version (`<kind>:<version>:<sha256>`).

## Decisions

1. **The key identifies content, not a run.** There is at most one job row
   per (kind, content). Re-running content resets that row: `state=queued`,
   `attempts=0`, `run_after=now()`, `finished_at=NULL`. The key scheme and
   unique constraint from ADR-0011 are unchanged, and no migration is
   needed.
2. **A job row describes the latest run.** Its `attempts`, `last_error`,
   `finished_at` and `updated_at` refer to the most recent run. Earlier
   runs are not kept. Job history is operational state, and nothing reads
   it (ADR-0011 §9: job lifecycle is not audited).
3. **Two commands re-run content**, both direct-database operator commands
   (ADR-0012):
   - `jobs requeue` re-runs **dead** jobs.
   - `jobs reprocess` re-runs **succeeded** jobs whose representation is
     stale (its `processor_version` differs from the processor's current
     `version`) or lost (the row is missing).

   Neither command touches queued or running jobs. Each reset is a single
   `UPDATE … WHERE state = <expected>`, so a job another command changed in
   the meantime is skipped rather than overwritten.
4. **Reprocessing is manual.** A processor version bump queues nothing on
   its own. The operator runs `jobs reprocess` after deploying, and can run
   `--dry-run` first to see how much work it would queue. Run it only after
   **every** worker runs the new processor version. An old worker could
   claim a reset job, write old-version text, and leave the content stale
   again. A version rollback also counts as stale ("differs", not "older"),
   so it re-runs content as well.
5. **Stale text stays readable.** Until a re-run completes, the existing
   representation keeps being served: `text_status` checks it before the
   job. `complete()` replaces it atomically, which changes the ETag.

## Consequences

- No priorities: a large reprocess shares the queue with new uploads, ordered
  by `run_after`. Uploads made during a big reprocess wait behind it. A
  priority or a `--limit` can be added if that becomes real.
- If a reprocess run dead-letters, its job row shows `dead`, and nothing
  records that an earlier run succeeded. The earlier representation is still
  served, so readers see no regression. The operator sees it in
  `jobs list --state dead`.
- A lost representation whose job is reset reads as 202 pending instead of
  404 `text_not_available`, like any queued job.
- ADR-0012's open item, reprocessing succeeded jobs, is resolved. With
  backfill (content that never had a job) and requeue (dead jobs), every
  content and job state now has a way to reach current derived text.
