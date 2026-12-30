# Agent skills

Two independent plugins for Codex. Install either one or both.

| Plugin | What it does | Example request |
| --- | --- | --- |
| [Dynamic Swarm](plugins/dynamic-swarm/skills/dynamic-swarm/SKILL.md) | Schedules independent agents, tracks work in SQLite and shows a live terminal graph. | `Use $dynamic-swarm to investigate this regression, write a failing test and verify the fix independently.` |
| [Screen a CV](plugins/screen-cv/skills/screen-cv/SKILL.md) | Compares the supplied CV with real job descriptions using independent reviewers. | `Use $screen-cv to evaluate my unchanged CV against these two postings.` |

## Install in Codex

Use a Codex CLI version with plugin marketplace support. Add the source once, then install the plugins you want.

```sh
codex plugin marketplace add jonah-davis/skills --ref main
codex plugin add dynamic-swarm@jonah-davis
codex plugin add screen-cv@jonah-davis
codex plugin list --json
```

Refresh the source with `codex plugin marketplace upgrade jonah-davis`. If you already have a standalone copy of a skill, choose one installation to avoid duplicate entries. Each skill can also be used as a standalone directory under `plugins/<name>/skills/<name>/`.

## How scheduling works

Dynamic Swarm fills available worker slots without asking for approval on each wave. A four-seat host can run one coordinator and three workers. It queues overlapping writers and refills seats when work completes. Each worker needs a distinct deliverable. The host launches agents and enforces its own limits. The Python tools manage scheduling and evidence.

New runs have no local token or lifetime start ceiling unless you set one. Review the [limits and commands](plugins/dynamic-swarm/skills/dynamic-swarm/references/operations.md) before running expensive tasks. For code changes, the [software factory example](plugins/dynamic-swarm/skills/dynamic-swarm/references/software-factory.md) shows how to separate implementation, integration and independent verification.

Keep journals, CVs, credentials and review evidence outside this repository. CV panel votes summarize the reviewers' decisions and do not predict the probability of an interview.

## Verify a checkout

Run from the repository root with Python 3.9 or later. The tests use the standard library and temporary journals. Host acknowledgements are simulated, so no external accounts or model calls are needed.

```sh
python -B -m unittest discover -s tests -v
```
