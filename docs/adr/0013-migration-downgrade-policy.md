# ADR-0013: Migration downgrades refuse rather than destroy data

**Status:** Accepted — 2026-12-10. Records the practice migrations 0003–0006 already followed, and extends it to 0002, which was the one exception.

## Context

Every migration has a `downgrade()`, and CI runs `alembic downgrade base &&
alembic upgrade head` on every push. CI's database is empty at that point,
so it proves the schema round-trips. It does not prove a populated
database can go back down.

On a populated database, several downgrades fail on purpose. Each
migration's docstring says so, but there was no single statement of the rule.
The V0.5a work log recorded the 0003 failure as "possibly intended, but
undocumented". It was intended. It just wasn't documented anywhere an operator
would look.

## Decisions

1. **A downgrade never destroys canonical or owed data.** If a downgrade
   would delete canonical data, it refuses instead. Canonical data means
   documents, versions, blobs, metadata and audit; owed data means
   unfinished jobs. The refusal is a loud error that leaves nothing
   half-applied. Alembic runs the whole command in one transaction
   (transactional DDL, no `transaction_per_migration`), so a refusal partway
   through `downgrade base` rolls the entire run back to where it started.
2. **Derived and operational-history data may be dropped.** Representations
   regenerate. Finished jobs (succeeded or dead) are a record of past work.
   Concurrency state such as `entries.revision` loses no document data.
3. **Narrowing a CHECK is a refusal too.** If rows that the newer migration
   allowed now violate a re-added, narrower CHECK, the downgrade fails. That
   happens for audit actions (0003, 0004) and audit target types (0004).
   Audit is append-only (ADR-0004), so history is never rewritten to make a
   downgrade pass.
4. **Each migration states its downgrade behavior** in its docstring:
   reversible, refuses when X exists, or drops derived Y.

## Behavior on a populated database

| Migration | Downgrade |
|---|---|
| 0006 processing jobs | Refuses while jobs are `queued` or `running`. Drops finished jobs and representations. |
| 0005 revision and field guard | Reversible. Drops `entries.revision` (concurrency state; counters restart at 1 on re-upgrade). |
| 0004 metadata schemas | Refuses if any schema or value exists. Also fails if V0.3 audit actions or schema-target events exist. |
| 0003 version audit actions | Fails if V0.2 audit actions (`DOCUMENT_VERSION_*`) exist. |
| 0002 repository kernel | Refuses if anything beyond the two seed rows exists (system principal, root folder). Guard added 2026-12-10. |
| 0001 baseline | Empty baseline; nothing to drop. |

Verified on a scratch database on 2026-12-10:
- **Queued jobs:** `downgrade base` refused at 0006, and nothing changed.
- **Idle queue with a versioned document:** it failed at 0003's CHECK, and
  the whole run rolled back to head (0006) with the document intact.
- **Idle queue with one single-version document and no metadata:** before
  the 0002 guard, it ran to base **without error and deleted the
  document**. With the guard, it refuses at 0002 and rolls back to head.
  `tests/test_migrations.py` covers this case on a scratch database.

## Consequences

- **A downgrade is not the rollback plan for a populated database.** The
  rollback plan is a backup taken before upgrading. Downgrades exist for
  development and for undoing a migration before data depends on it.
- **0002 had been out of line with this policy, and that caused real data
  loss.** Its downgrade dropped every document, version, blob row and audit
  event without a guard. The later migrations protected it only by
  accident: 0003's CHECK fails once anything has been versioned, and 0004
  refuses once metadata exists. So an archive with only single-version
  documents, no metadata, and an idle queue lost everything to
  `downgrade base`. 0002 now refuses as 0004 does.
- **The 0002 guard is deliberately broad.** Any non-seed principal blocks
  it, so a database that has served even one API request can't be taken
  below 0003. Downgrading that far only makes sense on a disposable
  database, and recreating that is cheaper than guessing which rows are
  safe to lose.
- New migrations follow Decisions 1–4. Reviewers check the docstring's
  downgrade statement the same way they check the upgrade.
