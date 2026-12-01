# Agent Monitor — Research Concept

**Status:** Exploratory; not approved for implementation.

## Objective
Observe a coding agent such as Claude Code and detect mistakes during development. The central research question is whether measurable guardrails can catch genuine mistakes without creating excessive false alarms or unnecessary human intervention.

## Proposed approach
- **Hooks:** Scripts triggered by agent events to log actions and enforce rules. A skill or instruction file guides the agent's response when stopped.
- **Rules:** Begin with scope creep. Flag a small request that produces an unexpectedly large diff or touches many files. Additional candidate signals: editing a file without reading it, claiming completion without tests, and repeating the same error.
- **Retry loop:** When a rule flags an action, block where feasible, explain the reason, and allow a different approach. Cap retries (approximately three or a time limit), then escalate to the owner with a summary.
- **Measurement:** Collect real session logs, label actual mistakes, and evaluate catches, missed mistakes, and false alarms. Treat diff size and similar signals as heuristics rather than proof of a mistake.
- **Optional later extension:** A small fine-tuned model, only if useful after evaluating rule-based monitoring.

## Motivation
Small requests can lead coding agents to rewrite unrelated systems and break dependent workflows. Scope control is therefore the initial priority.

## Intended deliverables
- Open-source hooks and skill package.
- Evaluation report based on real sessions.
- Write-up of findings, limitations, and human intervention requirements.

## Open decisions
- Should the monitor live inside Archivum, or be a separate project evaluated on Archivum?
- Exact rule thresholds, hook capabilities, retry limits, and evaluation protocol remain unverified or undecided.

Do not interpret these ideas as authorization to implement the monitor.
