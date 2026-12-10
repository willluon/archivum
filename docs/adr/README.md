# Architecture decision records

Each ADR records one significant decision: its context, the decision itself, and the consequences accepted. ADRs are never deleted. A later ADR amends or supersedes an earlier one and says so in its status line.

| ADR | Decision | Area |
|---|---|---|
| [0001](0001-separate-repo-modular-monolith.md) | Separate repository; modular monolith | Foundation |
| [0002](0002-postgres-triple-duty.md) | PostgreSQL serves three duties: relational core, full-text search, job queue | Foundation |
| [0003](0003-content-addressed-storage.md) | Content-addressed blob storage with blob-first write ordering | Storage |
| [0004](0004-audit-in-transaction.md) | Audit events are append-only and written in the same transaction as the change | Audit |
| [0005](0005-single-entries-table.md) | The repository tree is a single `entries` table | Repository |
| [0006](0006-kernel-schema-decisions.md) | Repository kernel schema decisions | Repository |
| [0007](0007-append-only-version-history.md) | Append-only version history: restore creates a new version | Versioning |
| [0008](0008-typed-eav-metadata.md) | Typed-EAV metadata storage with per-value provenance | Metadata |
| [0009](0009-schema-lifecycle.md) | Schema lifecycle draft → active → retired, structurally immutable after publication | Metadata |
| [0010](0010-http-contract.md) | The HTTP contract: aggregate revision ETags, preconditions, problem details, development actor | API |
| [0011](0011-processing-queue.md) | Processing queue semantics: leases, fenced completion, per-content idempotency | Processing |
| [0012](0012-operator-commands-direct-db.md) | Operator commands use the database directly, not the HTTP API | Operations |
| [0013](0013-migration-downgrade-policy.md) | Migration downgrades refuse rather than destroy data | Operations |
| [0014](0014-job-rows-are-reused.md) | A job row is reused when its content is re-run (amends 0011) | Processing |

New ADRs follow the existing format (Status, Context, Decisions, Consequences) and take the next number.
