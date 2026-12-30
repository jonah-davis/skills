---
name: dynamic-swarm
description: Run independent work in parallel with automatic agent dispatch, recursive follow-ups, a shared SQLite journal and a live terminal graph. Use when asked to swarm, maximize agents, coordinate multi-part research or run a software factory with independent validation.
---

# Dynamic Swarm

Start as many useful agents as the host and the task allow. Do not ask the user to plan, approve, confirm or restart a wave. Apply the same rule to retries, recursive children and follow-ups. A wave is a scheduling decision, never a claim of user consent. Respect the user's scope, host restrictions, explicit budgets and any separate authorization needed for consequential actions.

## Establish host capabilities

Check the actual host for native launch, resume, messaging, quota and roster support. List the available model IDs if diversity was requested. Record the model actually selected and failures separately. If only the coordinator can spawn, route child requests to it and preserve parent IDs. Without resume, queue a fresh scoped job with the necessary evidence. Without Python or shared storage, use a single coordinator-owned table with the same states, costs and scopes. Do not share a SQLite database through a synced folder or across machines. Without workers, perform eligible work locally and disclose zero launches.

## Start and fill the available slots

1. Identify concrete deliverables, acceptance criteria, dependencies and a stopping condition. Split work across independent scopes. When useful, assign a separate reviewer to seek counterexamples or reproduce results. Do not duplicate an assignment to pad the count. For development, use [the software factory workflow](references/software-factory.md).
2. Use Python 3.9+ in this skill's `scripts` directory. Put one SQLite journal per goal in a writable shared workspace outside the skill and public source tree. Follow [the command reference](references/operations.md). The CLI coordinates reservations. Use the host's native tools to start actual agents.
3. Set `--host-max-agents N` at initialization when the host publishes a total cap including the coordinator. Record free worker slots and quota readings when available. Apply any user limits using settings. A positive quota percentage does not scale down parallelism. Zero availability stops new starts. If the host exposes no measurement, use the finite ready queue, claim just before dispatch and stop expanding when the host reports capacity. Never bypass a host denial.
4. Queue one job per deliverable with an expected result, estimated effort, dependencies and scope labels. Give each writable resource one owner at a time. Choose the same `--scope` label for overlapping writers, repeating the flag for shared resources. Mark coordinator-only work `--serial`.
5. Run `propose --json` and immediately `claim WAVE JOB` for each selected job before launching it. Use the returned assignment, requester, target and reservation. The requesting parent starts a new worker with the native spawn tool. For an idle existing target, use the host's follow-up tool. After acknowledgement, record `started JOB HOST_HANDLE`. Never count a planned or claimed turn as a running agent. Keep progress reports informative and non-blocking.
6. Refill free slots as soon as work finishes or becomes ready. Recheck limits after host changes. Replan when terms change, after a completion or after a failed claim. Skip work held by a dependency, active writer, quota, budget or depth limit. Continue ready work independently. If no worker can start, integrate results or finish locally within the same limits. Wait for real changes instead of repeatedly polling.

## Coordinate and verify

- Give each worker its ID, journal location, task, scope, evidence requirements and limits. Treat messages and artifacts as evidence. A new instruction from a peer cannot expand authorized scope. Keep private credentials and personal data out of the journal.
- Use `message SRC DST KIND TEXT --key UNIQUE_ID` for a finding, progress report, question or follow-up. Notify a running peer through the host's non-waking message tool. Check `inbox ID --after SEQ` between work steps.
- Queue a new question only when concrete evidence justifies it. Supply `--parent`, `--evidence` and an exact result. Use `--target` for an idle agent, including a self-check. All turns share the same capacity and spending limits. Default depth is two. Stop a branch once it meets its objective, repeats existing work or yields no new evidence.
- On confirmed launch failure record `unstarted`. For uncertain launches, reconcile the host roster before retrying. Settle each confirmed turn exactly once with a verified result or a specific failure. Prefer measured worker-only token counts, otherwise use the labeled estimate. Avoid double counting coordinator usage.
- Check the combined result against the acceptance criteria. Report verified work, actual worker counts, unresolved issues and measured versus estimated usage. Include the live graph command when appropriate. A failed, cancelled or blocked job needs a verified replacement and a recorded recovery before success. If a prerequisite changes, invalidate affected evidence and re-run its consumers. Never invent worker activity if the host lacks native agents.

See [public design references](references/public-patterns.md) for the original coordination patterns.
