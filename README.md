# archivum

A portfolio-scale **Enterprise Content Management (ECM) platform** — a document
repository with durable document identity, content-addressed storage, dynamic
metadata schemas, versioning, audit, search, and asynchronous processing.

**Status: V0.5a — asynchronous processing.** Uploads and new versions of
plain-text and PDF documents enqueue text extraction in the same
transaction; `archivum worker` processes a PostgreSQL job queue (SKIP LOCKED
claims, leases with fenced completion, backoff retries, dead-lettering,
per-content idempotency — ADR-0011), and extracted text is served at
`GET /api/v1/documents/{id}/versions/{n}/text`.

V0.4 gave archivum its permanent external contract: a FastAPI service
under `/api/v1` (ADR-0010) over the proven
repository — permanent UUID identity, content-addressed blobs, append-only
version history with restore-as-new-version, and generic typed-EAV
metadata with provenance that survives human verification. Every mutation
of an existing resource requires `If-Match` against an aggregate-revision
ETag (428 when missing, 412 when stale — checked and incremented in one
atomic statement), which also closed V0.3's metadata last-write-wins
weakness. Errors are RFC 9457 `application/problem+json` with stable
codes; downloads stream with the content SHA-256 as their ETag; storage
internals never serialize. The CLI is a pure HTTP client (`archivum serve`
runs the server); `scripts/demo.sh` drives a live server end to end in CI.
Interactive docs at `/docs` when serving. Next: domain events and
thumbnails (V0.5b), then search (see [`docs/roadmap.md`](docs/roadmap.md)).

## What this is

archivum grows out of [a real capture tool](docs/current-system.md) I built and
ran in production during a municipal Building Department internship: a scanner
ingestion assistant that classifies scanned permits, extracts structured fields
(OCR + vision-model fallback), validates them against county reference data, and
routes everything through human verification before filing into a commercial ECM
(Laserfiche). Working next to Laserfiche taught me the larger problem space —
this project explores it from first principles at a scale one developer can
build honestly.

It is **not** intended to replace Laserfiche, be deployed by any municipality,
or hold production records. It is a serious independent system-design project.

## Core principles

- **A document is a durable logical entity, not a file path.** Identity is a
  permanent UUID; rename, move, re-metadata, and re-version never change it.
- **Logical state, binary content, and search index are separate concerns**
  with an explicit canonical-vs-derived split: if the search index is lost,
  no document is lost, and a rebuild command restores it.
- **Human-in-the-loop is architecture, not apology.** Extracted metadata is a
  suggestion until a person (or an explicit confidence policy) verifies it;
  verification is the canonicalization boundary, and every metadata value
  carries provenance.
- **Audit is not debug logging.** Business events (who did what to which
  object) are append-only records written in the same transaction as the
  change they describe.

## Stack

Python · PostgreSQL (relational core, full-text search, and job queue — one
system, three duties, each with a documented upgrade path) · SQLAlchemy 2.0 +
Alembic · FastAPI (from the API milestone) · content-addressed filesystem blob
store behind a `ContentStore` interface. Modular monolith; no microservices,
no Elasticsearch, no Kafka — see the ADRs for why not (yet).

## Development

```bash
docker compose up -d          # PostgreSQL 17 on localhost:5432
pip install -c constraints.txt -e ".[dev]"   # exact versions pinned in constraints.txt
alembic upgrade head
pytest
ruff check .
```

`DATABASE_URL` overrides the default connection string
(`postgresql+psycopg://archivum:archivum@localhost:5432/archivum`).

Downgrades are for development, not for rolling back a populated database:
they refuse rather than destroy data, so back up before upgrading (ADR-0013).

Operator commands for the processing queue use the database directly, like
`archivum worker` (ADR-0012):

```bash
archivum jobs backfill [--dry-run]       # enqueue processing for content stored before V0.5a
archivum jobs list [--state dead]        # recent jobs with attempts and last error
archivum jobs requeue JOB_ID             # retry a dead job (or --all-dead)
archivum jobs reprocess [--dry-run]      # re-run stale or lost text; after all workers are upgraded
```

## Documentation

- [`docs/roadmap.md`](docs/roadmap.md) — milestones V0 → V1.0 and beyond
- [`docs/architecture/overview.md`](docs/architecture/overview.md) — target
  architecture, domain model, canonical-vs-derived state map
- [`docs/adr/`](docs/adr/) — architecture decision records
- [`docs/current-system.md`](docs/current-system.md) — the predecessor capture
  tool and the design lessons carried forward
- [`docs/data-policy.md`](docs/data-policy.md) — why no real municipal data
  ever enters this repository
