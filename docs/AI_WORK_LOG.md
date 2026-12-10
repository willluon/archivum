# AI Engineering Work Log

## Purpose
Collect real evidence of AI usefulness, limitations, human intervention, and engineering outcomes over time. Append one entry per task. Record failures as well as successes. Do not invent time estimates, baselines, or test results; mark unknown values explicitly.

## Task entry template

### [Date] — [Task title]
- **Objective / acceptance criteria:**
- **Scope:**
- **AI involvement:** None / planning / implementation / review / testing / debugging / other (specify).
- **Human involvement:** Decisions, corrections, review, or manual implementation.
- **Outcome:** What worked, what failed, and what had to be corrected.
- **Scope deviations:** None or describe.
- **Verification:** Commands run, observed results, and checks not performed.
- **Time:** Approximate total elapsed time; AI and human time separately if known.
- **Comparison baseline:** Comparable manual task or estimate, if available; label estimates as such.
- **Status:** In progress / awaiting review / verified / blocked.
- **Evidence:** Relevant commit, diff, test output, or session reference, if available.

## Review after several weeks
Look for recurring task types where AI helps or hurts, common failure modes, human correction effort, and verified outcomes. Compare speed and reliability only where evidence supports the comparison. Avoid treating an AI-generated change as a productivity gain solely because it was generated quickly.

## Entries

### 2026-12-01 — Restore local dev environment and re-verify after inactivity
- **Objective / acceptance criteria:** After ~4 months inactive, confirm the project still builds and passes on current dependency versions, both in CI and locally (migrations up/down, lint, full test suite).
- **Scope:** Environment setup and verification only. No source code changes.
- **AI involvement:** Repository review (state, architecture, tests, blockers), next-task proposal, toolchain installation (Python 3.14, Docker Desktop via winget), running all checks.
- **Human involvement:** Chose Docker Desktop over native Postgres; approved pushing to the public repo.
- **Outcome:** Everything passed with no fixes needed. The review found the blockers: local Python was 3.11 (project requires >=3.14), no Docker/Postgres installed, and dependencies are lower-bound only, so drift was possible. A commit was also made with a personal email via global git config; the agent caught it before push and set a repo-local noreply identity.
- **Scope deviations:** None.
- **Verification:**
  - CI on push (`394ce85`): green (run 46716118298).
  - Local (Python 3.14.10, Postgres 17 in Docker): `alembic upgrade head`, `alembic downgrade base`, `alembic upgrade head` all clean; `ruff check .` passed; `pytest` 99 passed in 8.16s.
  - Resolved versions included fastapi 0.165.0, SQLAlchemy 2.1.9, alembic 1.20.1, pytest 9.2.0.
  - Not run locally: `scripts/demo.sh` (covered by CI).
- **Time:** Unknown; not measured.
- **Comparison baseline:** None.
- **Status:** Verified.
- **Evidence:** CI run 46716118298; local pytest output.
- **Follow-ups noticed (not acted on):** Starlette deprecation warning (`httpx` with `TestClient`, suggests `httpx2`); GitHub Actions warns `actions/checkout@v4` and `actions/setup-python@v5` target deprecated Node 20; dependencies are unpinned.

### 2026-12-01 — Fix three follow-ups: TestClient warning, deprecated CI actions, unpinned dependencies
- **Objective / acceptance criteria:** Remove the Starlette TestClient deprecation warning; move CI off actions that target deprecated Node 20; pin exact dependency versions for dev and CI. Tests, lint, and migrations must still pass.
- **Scope:** `pyproject.toml` (one dev dependency), `.github/workflows/ci.yml`, new `constraints.txt`, one README line. No source code changes.
- **AI involvement:** Investigation (read Starlette's import fallback, checked latest action releases and their Node runtimes and v7 breaking changes), implementation, verification, separate fresh-context AI review of the diff.
- **Human involvement:** Chose the pinning approach (constraints file over uv lock file or upper bounds) when the agent surfaced it as a decision.
- **Outcome:**
  - Added `httpx2` to dev deps (Starlette prefers it; `httpx` stays a runtime dependency for the CLI client). Warning gone.
  - Bumped `actions/checkout` v4→v7 and `actions/setup-python` v5→v7 (both node24; CI doesn't use the removed `pip-install` input).
  - Added `constraints.txt` from `pip freeze`; CI and README install with `-c constraints.txt`.
  - Agent's first draft of the constraints header had a regenerate command that would have overwritten the header itself; agent caught and reworded it.
  - AI review found no blocking issues. It flagged that the header claimed "verified in CI" before CI had run, which was reworded.
- **Scope deviations:** None.
- **Verification:**
  - Local: `ruff check .` passed; `pytest` 99 passed, 0 warnings.
  - Migration round trip (`upgrade head` → `downgrade base` → `upgrade head`) clean on a fresh scratch database.
  - CI on push (`ea231c8`): green (run 46719483580); 99 passed on Linux, Node 20 deprecation annotation gone, pinned versions installed.
- **Time:** Unknown; not measured.
- **Comparison baseline:** None.
- **Status:** Verified.
- **Evidence:** This commit's diff; local test output.
- **Follow-ups noticed (not acted on):** `alembic downgrade base` fails on a database that holds V0.2+ audit rows: migration 0003's downgrade re-adds a narrower audit action CHECK that existing rows violate. It is transactional, so nothing is left half-applied. CI is unaffected because it downgrades on an empty database. Possibly intended (lossy downgrade), but undocumented.

### 2026-12-01 — Write V0.5a spec (asynchronous processing)
- **Objective / acceptance criteria:** A reviewed spec for the next milestone, covering objective, current behavior, scope, non-goals, acceptance criteria, and affected components.
- **Scope:** `docs/specs/v0.5a-async-processing.md` only. No code.
- **AI involvement:** Read the roadmap, ADR-0002/0004, the architecture overview, and the repository write paths; surfaced decisions; drafted the spec.
- **Human involvement:** Decided the scope split (V0.5a/V0.5b), extraction formats (plain text + PDF via pypdf), and derived-state storage (new `representations` table). Approved the new read endpoint and the timing defaults.
- **Outcome:**
  - Spec approved.
  - While reading the code, the agent found that `scripts/demo.sh` uses text files labeled `application/pdf`. They would dead-letter under real PDF extraction, so the demo fix went into scope.
  - Agent's first draft specified a 202 response as problem+json, which RFC 9457 reserves for errors. The agent caught and corrected it before commit.
- **Scope deviations:** None.
- **Verification:** Not applicable (document only).
- **Time:** Unknown; not measured.
- **Comparison baseline:** None.
- **Status:** Verified (owner-approved).
- **Evidence:** This commit.

### 2026-12-01 — Implement V0.5a (job queue + text extraction)
- **Objective / acceptance criteria:** The 12 criteria in `docs/specs/v0.5a-async-processing.md`.
- **Scope:** Migration 0006; `processing/` module (queue, worker, processors); three enqueue hooks in the repository; text endpoint and DTOs; CLI `worker` and `text`; ADR-0011; demo, roadmap, and overview updates; pypdf dependency; 26 new tests.
- **AI involvement:** Implementation, tests, verification, separate fresh-context AI review, fixes from review.
- **Human involvement:** None during implementation (spec decisions made earlier). Awaiting owner review of the diff.
- **Outcome:**
  - All criteria met. The final suite has 125 tests: 99 existing and 26 new.
  - Chose pypdf 7.1.0 (18 days old) over the 5-day-old 7.2.0 as a supply-chain precaution.
  - Mutation checks (deliberately breaking code to confirm tests fail):
    - Removing fencing, SKIP LOCKED, or lease reclaim each failed at least one test.
    - Reverting the complete-inside-try fix failed its new test.
  - AI review found two real defects, both fixed with tests:
    - A read-order race in the text status lookup could briefly return a wrong 404 just before the 200. Fixed by reading the job before the representation.
    - A failure while saving results (e.g. unencodable surrogates in PDF text) escaped the retry/dead-letter path and could kill the worker. Fixed by sanitizing text and routing save failures through `fail()`.
  - Review also prompted: worker loop survives transient DB errors; fixed an inaccurate "regenerates later" comment; removed hardcoded processor names; added tests for fail() fencing, job payloads, and claim continuing past a dead-lettered job.
  - Agent mistakes:
    - A stray `cat` with no input hung a command until stopped.
    - A scripted file edit hit an encoding error mid-write and truncated the new, untracked `tests/test_processing.py` to zero bytes. The agent noticed the test count drop and rebuilt the file from its own earlier content.
    - Lesson: don't rewrite untracked files with ad-hoc scripts; use the editor tool.
  - Correction to an earlier entry: the `alembic downgrade` failure noted as a follow-up is intended behavior. Migrations 0002–0004 deliberately refuse lossy downgrades and say so in their docstrings. 0006 follows the same rule (refuses while unfinished jobs exist).
- **Scope deviations:** `archivum worker --drain` added beyond spec for the demo; recorded as a spec amendment after AI review and approved by the owner. README status paragraph updated to V0.5a at the owner's request.
- **Verification:**
  - `ruff check .` passed; `pytest` 125 passed.
  - Migrations up → down → up clean on a fresh scratch database.
  - `scripts/demo.sh` passed in a Linux python:3.14 container against local Postgres: pending before the worker, text after `worker --drain`.
  - Not run natively on Windows: Git Bash path mangling and CRLF line endings, local-only issues. CI on push (`cee3631`): green (run 46725992162); 125 passed on Linux, demo OK.
- **Time:** Unknown; not measured.
- **Comparison baseline:** None.
- **Status:** Verified (owner approved; CI green).
- **Evidence:** This commit's diff; local test and demo output.
- **Follow-ups noticed (not acted on):**
  - No backfill/reprocess command, so content from before V0.5a has no extracted text.
  - No CLI/HTTP surface for `requeue_dead`.
  - No pytest coverage of CLI exit codes; only the demo covers them.
  - Check the claim query with `EXPLAIN` once many succeeded jobs exist; they are never pruned.
  - CI demo logs warnings for leftover test jobs whose files were in pytest temp dirs.

### 2026-12-10 — Operator commands: backfill and dead-job tools (ADR-0012)
- **Objective / acceptance criteria:** Close two V0.5a follow-ups. Add `archivum jobs backfill [--dry-run]` for content stored before V0.5a, plus `jobs list` and `jobs requeue <id> | --all-dead`. Spec: `docs/specs/v0.5a-ops-backfill-dead-jobs.md` (9 acceptance criteria).
- **Scope:** `processing/__init__.py` (three new functions and a result dataclass), `cli.py` (`jobs` group), ADR-0012, README, spec, `tests/test_processing_ops.py`. One line in `CLAUDE.md` adds ADRs to the workflow at the owner's request. No schema or API contract change.
- **AI involvement:** Assessed repo state and proposed the task. Surfaced the scope and surface decisions. Wrote the spec, wrote tests before the implementation, and implemented. Started Docker remotely so database tests could run. Separate fresh-context AI review of the diff.
- **Human involvement:**
  - Chose the scope (backfill plus dead-job tools; reprocessing deferred).
  - Chose direct-database operator commands over HTTP admin endpoints.
  - Approved the spec.
  - Asked to keep ADRs as a standing workflow step.
- **Outcome:**
  - Three commands, all direct-database, like `worker`.
    - Backfill walks versions oldest first with keyset pagination, one transaction per batch. It reuses idempotent enqueue.
    - The dry run only reads. It tracks keys across batches so its counts match a real run.
  - **Bug found that predates this task:** `processing.enqueue()` always returned `False`, because SQLAlchemy 2.1 reports `rowcount = -1` for `INSERT … ON CONFLICT DO NOTHING`. No caller used the value, so V0.5a's tests never saw it. Backfill's counts exposed it. Fixed with `RETURNING id`, plus a regression test.
  - `enqueue_for_version` now returns how many jobs it queued. It returned None before, and its callers ignore the value.
  - ADR-0012 records the trust boundary (`DATABASE_URL`) and the rule for future commands: queue and internal-machinery commands use the database directly; user actions on documents go through the API.
  - Agent errors caught during the task:
    - A test helper changed states without updating `updated_at`.
    - A heredoc escaping mistake left a syntax error in `cli.py`; the next test run caught it.
  - **AI review** (fresh context, no shell, so it ran no tests) found nothing blocking. Acted on:
    - The dry-run test ran as a single batch, so it never tested cross-batch tracking. It now uses `batch_size=1`. A mutation check confirmed it fails when the cross-batch set is removed.
    - The dry-run test picked its surviving job by id order, not by content. It now selects by document.
    - `--limit` accepted 0 and negative values. It is now validated: argparse exits 2.
    - The backfill docstring now notes that a version committed mid-run behind the cursor can be skipped, which is harmless because its own transaction enqueued its jobs.
  - Kept as designed: `requeue --all-dead` with nothing dead prints `requeued: 0` and exits 1.
- **Scope deviations:** The `enqueue` return-value fix (outside the spec, flagged to the owner). The `CLAUDE.md` workflow line (owner request).
- **Verification:**
  - `ruff check .` passed.
  - `pytest` 137 passed, 0 skipped (125 before plus 12 new), against local Docker Postgres.
  - Live `archivum jobs` run against the dev database: help, backfill dry run, list, `requeue --all-dead` (exit 1 when nothing is dead), and malformed UUID rejection.
  - CI on push (`47187bb`): green (run 48549537347); 137 passed on Linux, demo OK.
- **Time:** Unknown; not measured.
- **Comparison baseline:** None.
- **Status:** Verified (owner approved; CI green).
- **Evidence:** This task's diff; local test and CLI output.
- **Follow-ups noticed (not acted on):**
  - Reprocessing of succeeded jobs, after a processor version bump or a lost `representations` row, is still missing. It is needed before V0.6 if extraction output changes.
  - The `alembic downgrade base` issue on populated databases is still undocumented (from 2026-12-01).
  - The claim-query `EXPLAIN` check and job pruning are still open.

### 2026-12-10 — Migration downgrade policy (ADR-0013) and 0002 data-loss fix
- **Objective / acceptance criteria:** Document the `alembic downgrade base` failure on populated databases, a follow-up from 2026-12-01. Record what each downgrade does to existing data, in a place an operator will find.
- **Scope:** New ADR-0013, one README paragraph, a refusal guard in migration 0002's downgrade, and new `tests/test_migrations.py`.
- **AI involvement:**
  - Read all six migrations and found the failure was deliberate: 0003's docstring documents it, as part of a refuse-rather-than-destroy practice across 0003–0006.
  - Drafted the ADR, then tested its claims on a scratch database.
- **Human involvement:** Asked for the documentation. Approved fixing 0002 once the agent surfaced the data-loss path.
- **Outcome:**
  - ADR-0013 records the policy that already existed: refuse rather than destroy canonical or owed data; derived and finished-job data may be dropped; narrowing a CHECK is a refusal too. It includes a per-migration table.
  - Scratch-database tests:
    - Queued jobs: 0006 refuses.
    - Versioned document: fails at 0003, and the whole `downgrade base` rolls back to head.
    - **One single-version document, no metadata, idle queue: `downgrade base` succeeds and deletes the document.** The cause is that 0002's downgrade has no guard.
  - **Agent error caught by verification:** the first ADR draft claimed `downgrade base` "succeeds only on a database with no documents". The scratch-database test disproved it before anything was committed. The 2026-12-01 note had called the issue "undocumented". It was in fact documented, per migration, but not anywhere an operator would look.
- **Fix:**
  - 0002's downgrade now refuses if any row beyond the two seed rows exists, in entries, principals, blobs or audit events.
  - Written test-first: on a scratch database holding one single-version document, `downgrade base` must refuse, stay at head, and keep the document. Before the guard, the test failed with "DID NOT RAISE".
  - A second test checks that an empty database still round-trips.
- **AI review** (fresh context; it read the code but ran nothing) found nothing blocking. It confirmed the 0002 guard is complete: the foreign keys mean every document and version row also implies a non-root entry or a blob. Acted on:
  - ADR wording for 0005 (it drops `entries.revision`).
  - `env.py` now uses `fileConfig(..., disable_existing_loggers=False)`. Running Alembic in-process from tests would otherwise silence loggers for the rest of the session.
  - Paths in the migration tests are now fixed relative to the test file. Verified by running from outside the repo.
  - try/finally around dropping the scratch database.
  - A comment explaining why the test's MIME type matters.
- **Scope deviations:** The 0002 fix grew out of the documentation task. The owner approved it after the agent surfaced it.
- **Verification:** Three scenarios run by hand on a scratch database (`downgrade_probe`, dropped afterwards). `ruff check .` passed. `pytest` 139 passed (137 plus 2 migration tests). CI on push (`ba83622`): green (run 48553023959); 139 passed, including the scratch-database migration tests; demo OK.
- **Time:** Unknown; not measured.
- **Comparison baseline:** None.
- **Status:** Verified (owner approved; CI green).
- **Evidence:** ADR-0013; scratch-database command output in this session.
- **Follow-ups noticed (not acted on):**
  - Downgrade refusals for 0003, 0004 and 0006 are verified by hand only. Only 0002's has a pytest.

### 2026-12-10 — Reprocess stale or lost derived text (ADR-0014)
- **Objective / acceptance criteria:** `archivum jobs reprocess [--dry-run]` re-runs succeeded jobs whose text came from an older processor version, or whose representation row is lost. Spec: `docs/specs/v0.5a-ops-reprocess.md` (8 acceptance criteria).
- **Scope:** `processing/__init__.py` (`reprocess` and `ReprocessResult`), `cli.py` (one subcommand), a comment in `documents.py`, README, ADR-0014, tests. No schema or API contract change.
- **AI involvement:** Drafted the spec with two decisions surfaced and recommendations made. Wrote tests before the implementation, implemented, ran a mutation check, and wrote the ADR. Separate fresh-context AI review.
- **Human involvement:** Chose to reset the existing job row rather than keep a new row per processor version, and chose a manual trigger over automatic. Approved the spec.
- **Outcome:**
  - Two-part reset per processor: stale (EXISTS a representation with a different `processor_version`) and lost (NOT EXISTS a representation). Both only touch `state = 'succeeded'` rows, as one UPDATE per condition, inside one transaction. The dry run counts with the same conditions.
  - ADR-0014: a job's key identifies content, not a run. The row is reused on re-run and describes the latest run. This amends ADR-0011 §2.
  - **Spec error caught by a test:** the draft said lost text keeps returning 404 until its re-run finishes. It returns 202 pending, because `text_status` falls back to the job state. The test written from the draft failed. The spec was amended, with no code change (202 is the more accurate answer).
  - Mutation check: with the `state = 'succeeded'` filter removed, 3 reprocess tests fail.
  - Agent tidy-up: one test called `reprocess` four times with an unclear expectation, and another used an annotation lookup instead of importing `ReprocessResult`. Both rewritten before review.
  - **AI review** (fresh context; read the code but ran nothing) found nothing blocking. The agent then printed the compiled SQL to confirm the subqueries tie each check to its own job and the count reads only `processing_jobs`. Acted on:
    - ADR-0014 and the README now say to run reprocess only after every worker is upgraded; otherwise an old worker can rewrite stale text. A version rollback also counts as stale.
    - The text-endpoint test finds the lost document's job by document, not by the order of job IDs.
    - Spec wording: two UPDATEs per processor kind, not one.
- **Scope deviations:** None.
- **Verification:**
  - `ruff check .` passed.
  - `pytest` 146 passed (139 plus 7 new).
  - Live `archivum jobs reprocess [--dry-run]` against the dev database: exit 0.
  - CI on push (`55e76ba`): green (run 48556690979); 146 passed on Linux, demo OK.
- **Time:** Unknown; not measured.
- **Comparison baseline:** None.
- **Status:** Verified (owner approved; CI green).
- **Evidence:** This task's diff; local test and CLI output.
- **Follow-ups noticed (not acted on):**
  - There are no queue priorities, so a large reprocess delays extraction for new uploads.

### 2026-12-10 — Restructure README; add ADR index
- **Objective / acceptance criteria:** Make the GitHub landing page less of a text wall without losing substance. Every fact in the old README is kept or linked, and every link and version claim is checked against the repo.
- **Scope:** `README.md` (restructured) and a new `docs/adr/README.md` (index of all 14 ADRs). Documentation only, on branch `readme-restructure` so the owner can review it rendered on GitHub.
- **AI involvement:** Proposed the structure, then wrote it and checked it against the repo.
- **Human involvement:** Raised the problem ("less of a text wall"). Reviews the rendered page.
- **Outcome:**
  - The two dense status paragraphs became a one-line summary, a milestone table, and a Mermaid architecture diagram. Design detail moved into short, grouped bullets with ADR references.
  - Quick start now includes `serve`, `worker` and the demo. The CLI is shown as two tables: HTTP commands and direct-database commands.
  - Added a CI badge. Docs links are now a table, including specs and the AI work log. The project background moved to the end.
  - The README is longer (960 words against 674) because the CLI tables are new content, but the first screen is now scannable.
  - Agent self-checks:
    - Every relative link exists.
    - Python 3.14, Postgres 17, FastAPI and pypdf all match `pyproject.toml` and `docker-compose.yml`.
    - The CLI command list was generated from the argparse definitions.
    - A comparison with the old README found two dropped details (the text endpoint path, "not to be deployed by a municipality"); both restored.
    - The first diagram draft showed the worker twice; fixed.
- **Scope deviations:** None.
- **Verification:** Link and fact checks as above. Mermaid rendering and badge display can only be confirmed on GitHub, which the owner reviews on the branch.
- **Time:** Unknown; not measured.
- **Comparison baseline:** None.
- **Status:** Verified (owner reviewed the rendered page on GitHub and approved the merge).
- **Evidence:** This branch's diff and the rendered README on GitHub.
- **Follow-ups noticed (not acted on):**
  - None. The repo description (it claimed search, which doesn't exist yet) and topics were updated with the owner's approval via `gh repo edit`.
