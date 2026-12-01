# Roadmap

Each milestone stays runnable, introduces few concepts, ships tests, and has
a concrete completion criterion. Versions are sequential but not sacred —
ordering changes get recorded here with a reason.

## V0 — Foundation *(done 2026-08-12)*

Repo scaffold, Docker Compose Postgres, Alembic baseline, CI (lint, migrate
up/down, tests), ADRs 0001–0005, this documentation set.
**Done when:** CI is green — including `alembic upgrade head` against a real
Postgres — on an empty-schema baseline.

## V0.1 — Repository kernel *(done 2026-08-12)*

Tables: `principals`, `entries`, `documents`, `document_versions` (single
version), `blobs`, `audit_events`. `ContentStore` interface + filesystem
implementation (content-addressed, ADR-0003). Services: create folder,
ingest document, get, rename, move, list. Thin CLI as the demo surface.
**Done when:** invariant tests pass — rename/move preserve ID; identical
bytes → one blob, two documents; blob-write failure leaves no DB row; DB
failure after blob write leaves only a harmless orphan blob; every mutation
has an in-transaction audit event; title collisions and cycles are rejected —
and a scripted CLI walkthrough (ingest → rename → move → fetch by unchanged
ID → audit trail → hash verify) runs clean.

## V0.2 — Versioning *(done 2026-08-12)*

v2…vN with an immutable version chain and current-version pointer; restore
creates a new version rather than rewinding the pointer, and current always
points at the highest version number (ADR-0007). Optimistic concurrency via
`expected_version` (checked under the documents-row lock; maps to ETags at
the API milestone). Version deletion deferred to V0.9.
**Done when:** creating vN+1 provably never mutates vN; version history is
listable; hash verification works per version; racing writers from the same
expected version yield one success and one conflict.

## V0.3 — Metadata schemas *(done 2026-08-12)*

Typed-EAV metadata (ADR-0008): one row per (document, field) with per-type
columns, per-value provenance (manual/extracted/imported/system), 0–1
confidence that survives human verification, and verification state.
Schema lifecycle draft → active → retired with structural immutability
after publication (ADR-0009); zero-or-one schema per document; required
means completeness, not existence. Three composite FKs make cross-schema
writes, type mismatches, and schema-replacement-with-values impossible in
PostgreSQL. Metadata changes do not create document versions; audit
carries field identity but never values. (`extraction_hint` deliberately
deferred to the processing milestone.)
**Done when:** "Building Permit" and "Invoice" are both defined as data —
zero code changes between them — values type-check at service and DB
layers, and machine provenance survives verification.

## V0.4 — API *(done 2026-08-12)*

FastAPI over the services under `/api/v1` — the permanent contract
(ADR-0010). Aggregate `entries.revision` backs ETags (`If-Match` required
on mutations of existing resources; 428 missing, 412 stale, checked and
incremented in one atomic statement inside the mutating transaction);
metadata concurrency is whole-document, resolving the V0.3 last-write-wins
weakness. RFC 9457 problem+json with stable codes; typed folder/document
resources; multipart streaming ingest; downloads with sha256 content
ETags; `X-Archivum-Actor` dev attribution (not authentication). The CLI is
a pure HTTP client and the demo runs against a live server. Migration
0005 also hardened field structural immutability with a database trigger.
**Done when:** every operation works through HTTP in tests, stale writes
provably mutate nothing, no storage internals leak, and the demo drives
the live server end to end.

## V0.5a — Asynchronous processing *(done 2026-12-01)*

V0.5 was split (2026-12-01): the domain-event outbox has no consumer until
search, so it moved to V0.5b with thumbnails. V0.5a ships the
`processing_jobs` table, a SKIP LOCKED worker with leases and fenced
completion, retries with backoff, dead-lettering, per-content idempotency
keys, enqueue-in-transaction, derived `representations`, and text extraction
(plain text + PDF) with a read endpoint (ADR-0011,
`docs/specs/v0.5a-async-processing.md`).
**Done when:** a killed worker mid-job loses nothing; a poisoned job dead-
letters after max attempts; processors are idempotent under forced retry.

## V0.5b — Domain events and thumbnails

Transactional outbox for domain events; thumbnail generation as the second
processor.

## V0.6 — Search

Postgres FTS (`tsvector`/GIN) over extracted text + structured metadata
queries through one endpoint. `reindex` command rebuilds from canonical
state.
**Done when:** dropping the index and reindexing yields identical results —
the derived-state claim, demonstrated.

## V0.7 — Capture client integration

The predecessor scanner gains an optional "submit to archivum" path behind a
config flag (its existing flow untouched); metadata arrives with provenance
carried over. Demonstrated with synthetic scans only.
**Done when:** a scanned batch lands in the repository with document IDs,
versions, metadata, and audit trail, end to end.

## V0.8 — Authorization

ACL entries on entries (single ID space per ADR-0005), folder inheritance,
group principals. Permission tests including the unauthorized-read behavior
decision (403 vs 404).
**Done when:** an unauthorized principal can neither read content nor
confirm a document's existence, and permission checks are tested at the API
boundary.

## V0.9 — Deletion lifecycle

Soft delete → recycle bin → explicit purge as distinct, audited actions.
Audit history survives purge. Blob GC design lands here.
**Done when:** delete is reversible, purge is explicit and irreversible, and
the audit trail of a purged document remains queryable.

## V1.0 — Cohesive demo

Generated synthetic corpus (permits, invoices, contracts for a fictional
municipality), seeded walkthrough, docs current, possibly a minimal
read-only web UI if it earns its place.

## Later — designed subsystems, each with its own ADR

Workflow engine (definitions vs instances, persistent execution state) ·
records management (retention, cutoff, holds, disposition) · generalized AI
extraction (extraction hints come alive; the predecessor's permit extractor
as the first pluggable implementation) · forms/structured intake · semantic
search.
