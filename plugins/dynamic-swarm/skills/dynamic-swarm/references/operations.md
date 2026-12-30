# Run and inspect a swarm

Run these commands from the skill's `scripts` directory with Python 3.9 or newer. Use an absolute journal path shared by the workers. The examples abbreviate that path to `run.sqlite`. Python's standard library handles the ledger and graph. The agent host supplies worker execution.

## Schedule without prompts

For a host with **four total seats including the coordinator**, start a run as follows. Substitute the real limit. Omit the flag when unknown.

```sh
python swarm.py run.sqlite init "Check release notes against the change list" --host-max-agents 4
python swarm.py run.sqlite queue facts "Compare API changes" --result "Verified list with source locations" --complexity 3
python swarm.py run.sqlite queue examples "Run the documented examples" --result "Test evidence and differences" --complexity 2
python swarm.py run.sqlite queue risks "Look for upgrade hazards" --result "Reproduction steps or a clean report"
python swarm.py run.sqlite propose --json
```

Read each returned `selected` entry and use the returned wave ID in place of `WAVE`. Claim and dispatch each turn without pausing for user input. `review WAVE` prints a summary only. No approval command is needed. A new proposal supersedes unclaimed work in older waves. A claim checks the remaining wave under a SQLite write transaction. If it fails, inspect state and replan.

```sh
python swarm.py run.sqlite claim WAVE facts
```

Do the host action between `claim` and `started`. Do not substitute an invented handle.

| Claim or outcome | Host action | Journal action |
| --- | --- | --- |
| New worker | Have the named parent call the native spawn tool once with the assignment and limits. | `started JOB RETURNED_HANDLE` |
| Idle target | Resume the returned `target_host` with the native follow-up tool. | `started JOB EXISTING_HANDLE` |
| Confirmed refusal | Stop launches at a host limit. Refresh availability before refilling. | `unstarted JOB "Reason"` |
| Acknowledgement lost | Keep the claim. Reconcile the live roster and result history before retrying. | Record exactly one confirmed outcome. |

The host call and the local reservation cannot be one atomic operation. Never repeat an uncertain launch based on an empty graph. Retry confirmed failures with a new ID only when conditions have changed. If the host exposes no agent tools, do eligible work locally and disclose the limitation.

## Capacity and budgets

- Prefer the host's advertised limit and current free seats. `limits --slots 3 --remaining 12` records **three additional free worker seats** and **12% quota left**. Use only measured values. A positive percentage does not imply a worker count. A zero in either field blocks dispatch until a positive reading for that field replaces it. Omitted readings are retained. Update free seats when an outside worker finishes or a slot is released.
- Use the most restrictive applicable quota window. If available, inspect the host's `get_usage_limits` or [app-server rate limits](https://learn.chatgpt.com/docs/app-server). Record no identifiers or raw responses. Unknown or stale readings do not impose a one-worker limit. The last seat cap still applies. An observed block always takes precedence.
- The smaller of `host_max_agents` and `max_agents` is the total ceiling including the coordinator. With neither configured, the planner uses available seats or the finite queue. The host makes the final decision. Claimed, running and waiting turns hold reservations. Fresh proposals never revoke live claims.
- New runs have no additional default token, dollar or lifetime start cap. A run still stops at the finite work, host, user and depth limits. Explicit limits are mandatory. Use `init GOAL --settings FILE` or `configure FILE` with a JSON object. Example for a deliberately limited run:

```json
{
  "max_agents": 6,
  "max_depth": 2,
  "max_starts": 18,
  "token_budget": 50000,
  "reserve_tokens": 2400
}
```

- The planner considers higher `--priority` values first, then queue order. It skips work that does not fit. Complexity 1–5 estimates input/output tokens at 500/200, 1000/450, 1800/800, 3200/1400 and 5000/2200, plus 250 input and 80 output per start. Supply `--input-tokens` and `--output-tokens` before overhead when context or tool output changes an estimate.
- A token cap reserves 2,400 tokens for completion by default. For a dollar cap, supply `usd_budget`, `reserve_usd`, `input_usd_per_million` and `output_usd_per_million` at initialization. Work stays queued when pricing is unavailable. Keep one conservative rate schedule per run. These controls limit new admissions. Actual usage can exceed estimates.
- A journal from the older manual version retains its implicit four-agent, twelve-start, complexity-two and 24,000-token limits. Replan with `propose` to replace an old pending wave. Use a new journal for the new defaults.

## Dependencies and follow-ups

Use `--after JOB [JOB ...]` for prerequisites. Queue prerequisites first. A prerequisite must be done or have a verified recovery before its consumers can run. Use `--scope LABEL` repeatedly for resources a writer needs. Pick consistent labels using letters, digits, hyphens and underscores. Labels serialize writers in this journal. They do not provide filesystem locks. See the [software delivery example](software-factory.md).

```sh
python swarm.py run.sqlite message facts examples finding "The client return type changed" --key client-result
python swarm.py run.sqlite inbox examples --after 0
python swarm.py run.sqlite queue verify "Check the affected example" --parent facts --target examples --evidence "Finding client-result" --result "Updated verification report"
python swarm.py run.sqlite settle examples done "Compared all examples"
python swarm.py run.sqlite propose --json
```

Use the same parent and target for a justified self-check. For a new child, omit the target and keep the requesting parent active until the launch is acknowledged. Resuming an idle agent counts as a start and increases causal depth. Send in-turn messages directly to running workers without creating duplicate assignments.

## Inspect, recover and finish

Use `python swarm_view.py run.sqlite --watch` in a separate terminal. Use `--replay` to replay events, `--at 12` for an earlier snapshot or `--agent facts` to focus on a worker. Check `python swarm.py run.sqlite state` to reconcile outstanding claims and evidence after interruption.

Record `status JOB waiting "Reason"` for a live worker awaiting information. Record `settle JOB done "Evidence" --input-tokens N --output-tokens M` with disjoint measured usage when available. Omit both counts to book the estimated reservation. For coordinator totals use `root-usage TOKENS --usd USD` with cumulative, coordinator-only values. Keep quota percentages separate from costs.

Resolve work completed locally with `resolve JOB done "Evidence"`. Mark failures, blocked dependencies and cancellations explicitly. Do not call blocked jobs successful. After all assignments are reconciled, record `finish done "Verified outcome"` or the relevant failure state.

## Recovery drill

For a failed job named `build` holding scope `artifacts`, queue a distinct repair. Preserve the prerequisite list of the original job. Do not include the failed job itself as a prerequisite. Dispatch and settle the repair normally.

~~~sh
python swarm.py run.sqlite queue rebuild "Repair failed build" --scope artifacts --result "Verified artifact and log"
python swarm.py run.sqlite propose --json
~~~

After checking the new artifact and settling `rebuild` as done, run the following.

~~~sh
python swarm.py run.sqlite recover build rebuild "Checked matching artifact and passing build log"
python swarm.py run.sqlite propose --json
~~~

A replacement must be queued after the original failure, cover the original write scopes and respect the prerequisites. Each successful replacement covers one failed, cancelled or blocked job. Keep both histories and charges. A premature local `resolve ... done` cannot bypass a dependency or active writer. An unrecovered failure prevents `finish done`. If repair is out of scope, record the actual non-success outcome.

On restart inspect `state` for pending_dispatch, reservations and host handles. Resolve uncertain launches through the host before retrying. Admissions include reservations and are distinct from confirmed turns. Quota and slot observations have separate timestamps. Unknown coordinator spending remains unknown. With a dollar cap, report cumulative coordinator tokens and cost via `root-usage` before relying on a new admission. Never fill in an unknown amount with zero.
