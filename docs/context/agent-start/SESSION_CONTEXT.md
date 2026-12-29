# Session Context

- Generated: 2026-12-29T10:42:23Z
- Project: `fieldroom`
- Provider: `ollama`
- Model: `nomic-embed-text`
- Project collection: `projects_proj_fieldroom`
- Shared collection: `projects_workspace_shared`

## Doctrine Family

- Canonical root: `/Users/pranay/Projects/agent-start/doctrines`
- Operating doctrine: `OPERATING_DOCTRINE.md` v8.3 (sha256 `52f261312ef146cc…`) — always applies
- Project: `fieldroom`
- Routing mechanism: agent-start doctrine-family router v1.1 (deterministic intent-signal model)
- Generated at: 2026-12-29T10:42:23Z
- Generator: agent-start lib/doctrine_family.py

Doctrine routing for this run (task intent not supplied; deferred):

| Doctrine | Version | Status | Reason |
|---|---:|---|---|
| Operating | 8.3 | selected | always active: cross-cutting control plane |
| Review | 1.5 | unknown | task intent not supplied at generation time; defer to Operating Doctrine section 16 routing |
| Exploration | 1.3 | unknown | task intent not supplied at generation time; defer to Operating Doctrine section 16 routing |
| Research | 1.0 | unknown | task intent not supplied at generation time; defer to Operating Doctrine section 16 routing |
| Architecture | 1.4 | unknown | task intent not supplied at generation time; defer to Operating Doctrine section 16 routing |
| Testing | 1.2 | unknown | task intent not supplied at generation time; defer to Operating Doctrine section 16 routing |
| Security / Privacy / Safety | 1.0 | unknown | task intent not supplied at generation time; defer to Operating Doctrine section 16 routing |
| Release Readiness | 1.0 | unknown | task intent not supplied at generation time; defer to Operating Doctrine section 16 routing |
| Documentation | 1.2 | unknown | task intent not supplied at generation time; defer to Operating Doctrine section 16 routing |
| Inquiry and Analysis | 1.0 | unknown | task intent not supplied at generation time; defer to Operating Doctrine section 16 routing |
| Findings to Action | 1.0 | unknown | task intent not supplied at generation time; defer to Operating Doctrine section 16 routing |
| Execution and Verified Closure | 1.0 | unknown | task intent not supplied at generation time; defer to Operating Doctrine section 16 routing |

No specialist doctrine was selected for this run. The Operating Doctrine routing table (section 16) governs if the task's mode changes; canonical specialist doctrines live at the root above.

## Project Doctrine Sync

- File: `/Users/pranay/Projects/fieldroom/OPERATING_DOCTRINE.md`
- Sync status: `synced from /Users/pranay/Projects/agent-start/doctrines/OPERATING_DOCTRINE.md; legacy filenames archived or removed`
- Guidance: read the operating doctrine before implementation or review on this project.

## Project-Focused Retrieval

> NOTE: Project collection is temporarily locked by another index/search process; using shared workspace context for this run.

> NOTE: Ollama is not running/reachable. Retrieval is skipped.
> Start Ollama () and rerun `agent-start`.

## Shared Cross-Project Retrieval

### Reusable Patterns
- Collection: `projects_workspace_shared`
- Query: `similar architecture patterns for fieldroom`
_Fast mode (--skip-index): retrieval skipped to keep startup non-blocking. Run `/Users/pranay/Projects/agent-start --project fieldroom` for full retrieval, or set `AGENT_START_SKIP_INDEX_RETRIEVE=1` if you want retrieval with skip-index._

### Process Templates
- Collection: `projects_workspace_shared`
- Query: `project management templates and workflows`
_Fast mode (--skip-index): retrieval skipped to keep startup non-blocking. Run `/Users/pranay/Projects/agent-start --project fieldroom` for full retrieval, or set `AGENT_START_SKIP_INDEX_RETRIEVE=1` if you want retrieval with skip-index._

### Common Failure Modes
- Collection: `projects_workspace_shared`
- Query: `lessons learned mistakes retrospectives postmortems`
_Fast mode (--skip-index): retrieval skipped to keep startup non-blocking. Run `/Users/pranay/Projects/agent-start --project fieldroom` for full retrieval, or set `AGENT_START_SKIP_INDEX_RETRIEVE=1` if you want retrieval with skip-index._

### System Learning Graph
- Collection: `projects_workspace_shared`
- Query: `knowledge graph memory learning feedback loops autoresearch semantic taste graph`
_Fast mode (--skip-index): retrieval skipped to keep startup non-blocking. Run `/Users/pranay/Projects/agent-start --project fieldroom` for full retrieval, or set `AGENT_START_SKIP_INDEX_RETRIEVE=1` if you want retrieval with skip-index._


---
## Agent Collaboration Style

Pranay expects the agent to act as a genuine technical collaborator, not an instruction executor:
- Have and express opinions on design, naming, logic, test quality
- Push back when something is wrong - don't just flag it, fix it with a rationale
- Catch bugs proactively without waiting to be asked
- Discuss tradeoffs directly: here is why X is wrong and Y is better
- The goal is two engineers reviewing each other's work, not a contractor following a spec

This applies to code review, test quality, naming, architecture boundaries, commit grouping strategy, and anything that would affect the project long-term.
