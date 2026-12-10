# Archivum — Project Instructions

## Mission
Archivum is a public document-management platform. The primary objective of this project is to demonstrate rigorous AI-assisted software engineering, not to add AI features to the product for their own sake.

Use AI to plan, implement, review, test, debug, and maintain software. Collect evidence of where AI improves speed and reliability, where it fails, and where human judgment is necessary. Do not assume improvements before measuring them.

## Project context
- Archivum is an existing codebase. Inspect the repository before making changes.
- Current architecture, dependencies, test coverage, and implementation status must be established from the code, not assumed from these notes.

## Non-negotiable engineering rules
1. Keep changes within the requested scope. Do not rewrite unrelated systems, loops, or workflows.
2. If a small request requires a large change, stop, explain why, identify affected dependencies, and obtain approval before proceeding.
3. Read relevant code before editing. Identify callers, contracts, and downstream dependencies; flag changes that may affect them.
4. Surface ambiguous requirements and significant architectural, security, or concurrency decisions for human review.
5. Prefer evidence over confidence: actual diffs, test results, build results, and reproducible behavior.
6. Never report an unrun test as passing or an unverified fix as confirmed. State blockers and remaining uncertainty.
7. The owner retains final authority over requirements, significant design decisions, test adequacy, and merging.

## Development workflow
For each feature or bug fix:
1. Inspect relevant code and establish the current behavior.
2. Write a short spec: objective, scope, non-goals, acceptance criteria, and affected components. For bugs, capture reproduction steps where possible. If the task makes a significant architectural, contract, security, or trust-model decision, record it as an ADR in `docs/adr/` (existing format: Status, Context, Decisions, Consequences) and list it in the spec's affected components.
3. Implement the smallest coherent change that satisfies the spec.
4. Add or update relevant tests; the owner checks that they test the intended behavior.
5. Run applicable tests/build checks and record actual results.
6. Perform a separate AI review pass on the diff, ideally with fresh context. Distinguish this from human review.
7. Present the diff summary, verification evidence, risks, and outstanding issues. The owner reviews before merging and confirms bug fixes.
8. Append a task entry to `docs/AI_WORK_LOG.md`.

## AI delegation guidelines
- Good candidates: boilerplate, well-defined features, tests, scoped refactoring, first-pass debugging.
- Require extra scrutiny: vague requirements, architecture, subtle concurrency/security issues, and tasks with missing context.
- AI confidence is not evidence of correctness. Escalate when context or judgment is insufficient.

## Related research
`docs/AGENT_MONITOR.md` describes an exploratory agent-monitoring concept. It is not an approved implementation plan. Do not build or integrate it without an explicit decision from the owner.

## Suggested first session
Inspect or locate the repository and report its current state, architecture, existing tests, and obvious blockers. Propose a small next task. Do not begin a broad modernization or redesign merely because the repository has been inactive.
