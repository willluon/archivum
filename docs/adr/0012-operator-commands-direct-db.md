# ADR-0012: Operator commands use the database directly, not the HTTP API

**Status:** Accepted — 2026-12-10

## Context

V0.5a left two operational gaps (spec:
`docs/specs/v0.5a-ops-backfill-dead-jobs.md`). Content stored before
migration 0006 has no processing jobs. Dead-lettered jobs can only be
recovered with hand-written SQL, because `requeue_dead` has no caller.
Both need a surface.

ADR-0010 made the CLI a pure HTTP client of the permanent `/api/v1`
contract. Two commands were already exceptions: `serve` and `worker` are
server-side processes that read `DATABASE_URL`. The API has no
authentication yet. `X-Archivum-Actor` is attribution, not identity.

## Decisions

1. **Queue operations are operator commands, not API resources.** The new
   `archivum jobs backfill | list | requeue` group connects to PostgreSQL
   directly, as `worker` does. No `/admin` routes are added.
2. **Trust boundary: whoever has `DATABASE_URL`.** These commands grant
   nothing that database credentials don't already grant. An HTTP admin
   endpoint without authentication would give every client that can reach
   the API the power to re-run or enumerate jobs.
3. **The rule for future commands:** a command that acts on the queue or
   other internal machinery, and that only the deployer should run, belongs
   with these direct-database commands. A command a user runs on documents,
   folders, schemas or metadata goes through the API, keeping ADR-0010's
   contract the single path for user actions.
4. **Job lifecycle stays unaudited** (ADR-0011 §9). Requeue and backfill
   change operational state, not business objects, so they write no audit
   events.

## Consequences

- An operator needs database access to run these commands. That is
  reasonable at this scale, and it matches how `worker` is deployed.
- Once authentication and roles exist, an authenticated admin API can wrap
  the same service functions (`backfill`, `list_jobs`, `requeue_dead`,
  `requeue_all_dead`) without changing their semantics. That would revisit
  this ADR, not ADR-0010.
- The CLI now has two kinds of commands. The module docstring and the README
  name the direct-database ones, so the split is explicit rather than
  accidental.
- ADR-0011's consequence that content from before V0.5a "has no job until
  it is restored or re-added" is resolved by `jobs backfill`. Reprocessing
  of succeeded jobs, after a processor version bump or a lost
  representation row, remains open.
