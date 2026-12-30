# Public swarm skills and plugins

Checked December 11, 2026, Pacific time. The GitHub links below pin the revisions inspected. Each resource contributes a specific design choice.

| Public resource | What the source does | How to apply it |
| --- | --- | --- |
| **Superpowers** · `dispatching-parallel-agents` | Assigns each worker an independent problem, a bounded scope, and an expected output. It calls for checking the combined result when workers return. | Count independently actionable assignments when choosing the wave size. When both workers would edit the same implementation, give it one owner. [Skill at the December 11 revision](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/dispatching-parallel-agents/SKILL.md) |
| **Codex-Spawn** · `codex-spawn` | Its root session chooses zero, one, or multiple workers, checks a budget before dispatch, and sends each worker a compact assignment. It expressly confines delegation to the root. | Reuse its admission check for every proposed branch. In this skill, descendants can initiate follow-ups, so every depth draws on one run-wide budget. [Skill at the August 8 revision](https://github.com/EndUser123/Codex-Spawn/blob/0f0673deb237db55e053be7829af18008c431e9b/skills/codex-spawn/SKILL.md) |
| **Swarm** · `fcarucci/Swarm` | Publishes a Codex plugin with a shared message board, roster, and `swarm watch`. Its full installation has its own hooks and setup. | Record the sender, recipient, task, and event kind. Keep a delegation edge visible after a worker sends a finding to a peer. [Plugin README](https://github.com/fcarucci/Swarm/blob/450d46641654af2414a9c7f414a82d72640469da/README.md) · [v0.3.6 manifest](https://github.com/fcarucci/Swarm/blob/450d46641654af2414a9c7f414a82d72640469da/.codex-plugin/plugin.json) |

## Runtime details that affect the design

- A queued message and a new turn are distinct events. OpenAI documents `send_message` as queuing information and `followup_task` as starting or resuming a non-root agent. Check the host's available primitives when implementing a follow-up. [OpenAI multi-agent collaboration actions](https://developers.openai.com/api/docs/guides/responses-multi-agent)
- Metering needs a defined scope. In the Agents API, turn usage can be missing and a root total can include child turns. Keep a missing observation explicit and reconcile using one accounting basis. Cached input rates, tool charges, and services can affect the eventual invoice. [OpenAI observability and usage](https://developers.openai.com/api/docs/guides/agents-api/observability)

## Field reports reviewed 2026-12-29

- [OpenAI, Symphony, April 2026](https://openai.com/index/open-source-codex-orchestration-symphony/) describes orchestrating work from issue states with isolated workspaces. Use explicit lifecycle transitions and reconcile interrupted work.
- [StrongDM, February 2026](https://factory.strongdm.ai/) describes an engineering team using external scenarios and simulated integrations. Keep independent acceptance cases and mark what mocks cannot verify.
- [Cursor, January 2026](https://cursor.com/blog/scaling-agents) reports coordination problems at high concurrency. Use explicit ownership, evidence at handoff and reconciliation of abandoned work.
- [Cursor, July 2026](https://cursor.com/blog/agent-swarm-model-economics) compares agents on a specific workload with held-out checks. Evaluate the finished artifact against fixed criteria and record cost. Recheck on the actual task before choosing a model or asserting a speedup.

These are first-party accounts. Maximum useful concurrency is a scheduling preference. It carries no guarantee of lower cost, lower latency or higher quality.
