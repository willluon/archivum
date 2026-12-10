# archivum

[![CI](https://github.com/willluon/archivum/actions/workflows/ci.yml/badge.svg)](https://github.com/willluon/archivum/actions/workflows/ci.yml)

**A portfolio-scale enterprise content management (ECM) platform.** It is a
document repository with permanent document identity, content-addressed
storage, versioning, typed metadata, audit, and background processing,
built on PostgreSQL.

> A serious independent system-design project, not a product. It is not meant
> to replace a commercial ECM, be deployed by a municipality, or hold real
> records. See [Background](#background).

## Status

**Current: V0.5a, asynchronous processing.** Next: V0.5b (domain events,
thumbnails), then V0.6 (search). Full plan: [`docs/roadmap.md`](docs/roadmap.md).

| Milestone | Delivers | |
|---|---|---|
| V0 | Scaffold, Postgres, migrations, CI | ✅ |
| V0.1 | Repository kernel: folders, documents, blobs, audit | ✅ |
| V0.2 | Immutable version history, restore as a new version | ✅ |
| V0.3 | Metadata schemas defined as data, with provenance | ✅ |
| V0.4 | HTTP API: the permanent `/api/v1` contract | ✅ |
| V0.5a | Job queue, text extraction (plain text, PDF), operator tools | ✅ |
| V0.5b | Domain-event outbox, thumbnails | Next |
| V0.6 | Full-text and metadata search | Planned |

## Architecture

```mermaid
flowchart LR
    CLI[CLI] -->|HTTP| API["API<br/>/api/v1"]
    API --> SVC[Services]
    SVC --> DB[("PostgreSQL<br/>state · audit · jobs")]
    SVC --> CS[("ContentStore<br/>content-addressed blobs")]
    W[Worker] --> DB
    W --> CS
    OPS["jobs commands"] -.->|direct| DB
```

A modular monolith. PostgreSQL holds relational state, the audit trail and
the job queue, and will hold the search index too (ADR-0002). File bytes live
behind a `ContentStore` interface, and API responses never expose storage
paths. Details: [`docs/architecture/overview.md`](docs/architecture/overview.md).

## Design highlights

**Identity and storage**
- A document is a durable entity, not a file path. Its UUID never changes
  through rename, move, new metadata, or new versions.
- Content is addressed by its SHA-256: identical bytes are stored once. Bytes
  are written before any row references them (ADR-0003).

**History and audit**
- Versions are append-only. Restoring an old version creates a new one, so
  history is never rewritten (ADR-0007).
- Audit records business events (who did what to which object). Each event
  is written in the same transaction as the change it describes (ADR-0004).

**Metadata**
- Schemas such as "Building Permit" or "Invoice" are defined as data, with no
  code changes between them (ADR-0008, ADR-0009).
- Every value carries provenance (manual, extracted, imported, system) and a
  confidence score. Extracted values stay suggestions until a person
  verifies them.

**API contract** (ADR-0010)
- Changes to an existing resource require `If-Match`. A missing header
  returns 428 and a stale one returns 412, so concurrent writes never
  overwrite each other silently.
- Errors use RFC 9457 `application/problem+json` with stable codes.
- Downloads stream with the content SHA-256 as their ETag. Interactive docs
  are at `/docs` while serving.

**Processing** (ADR-0011, ADR-0014)
- Text-extraction jobs are queued in the same transaction as the upload.
- Workers claim jobs with `SKIP LOCKED` leases. A crashed worker loses
  nothing, failures retry with backoff, and poison jobs are dead-lettered.
- Derived text is keyed by content, so it is computed once per file and can
  always be regenerated. It is served at
  `GET /api/v1/documents/{id}/versions/{n}/text`.

## Quick start

```bash
docker compose up -d                          # PostgreSQL 17 on localhost:5432
pip install -c constraints.txt -e ".[dev]"    # exact versions pinned
alembic upgrade head
pytest && ruff check .

archivum serve                                # API on http://127.0.0.1:8000
archivum worker                               # in another terminal
bash scripts/demo.sh                          # end-to-end walkthrough (runs in CI)
```

`DATABASE_URL` overrides the default connection string
(`postgresql+psycopg://archivum:archivum@localhost:5432/archivum`).

## CLI

Everyday commands go through the HTTP API (`ARCHIVUM_API_URL`, default
`http://127.0.0.1:8000`):

| Area | Commands |
|---|---|
| Folders and documents | `mkdir` · `ingest` · `ls` · `info` · `rename` · `mv` |
| Versions | `versions` · `version-add` · `restore` · `verify` · `text` |
| Audit | `audit` |
| Metadata schemas | `schema create` · `schema field-add` · `schema publish` · `schema show` |
| Document metadata | `metadata assign` · `metadata set` · `metadata verify` · `metadata show` |

Server-side commands use the database directly (ADR-0012):

| Command | Does |
|---|---|
| `serve` | Run the API server |
| `worker [--once \| --drain]` | Process the job queue |
| `jobs backfill [--dry-run]` | Queue processing for content stored before V0.5a |
| `jobs list [--state dead]` | Recent jobs, with attempts and last error |
| `jobs requeue JOB_ID \| --all-dead` | Retry dead jobs |
| `jobs reprocess [--dry-run]` | Re-run stale or lost text. Run it only after every worker is upgraded. |

`archivum <command> --help` shows the options for each command.

> **Migrations:** downgrades are for development. They refuse rather than
> destroy data, so back up before upgrading a real database (ADR-0013).

## Stack

Python 3.14 · PostgreSQL 17 · SQLAlchemy 2 + Alembic · FastAPI · pypdf.
There are no microservices, no Elasticsearch, and no Kafka. The ADRs explain
why not (yet).

## Documentation

| | |
|---|---|
| [Roadmap](docs/roadmap.md) | Milestones V0 → V1.0 and beyond |
| [Architecture overview](docs/architecture/overview.md) | Domain model, canonical vs derived state |
| [Decision records](docs/adr/README.md) | 14 ADRs: what was decided and why |
| [Specs](docs/specs/) | Per-feature specs with acceptance criteria |
| [AI work log](docs/AI_WORK_LOG.md) | How AI-assisted development went, task by task |
| [Data policy](docs/data-policy.md) | Why no real municipal data ever enters this repo |

## Background

archivum grows out of [a capture tool I built and ran in
production](docs/current-system.md) during a municipal Building Department
internship. That tool classified scanned permits and extracted their fields
with OCR and a vision-model fallback. It validated them against county
reference data, and routed everything through human verification before
filing into a commercial ECM (Laserfiche).

Working next to Laserfiche showed me the larger problem space. This project
explores it from first principles, at a scale one developer can build
honestly.
