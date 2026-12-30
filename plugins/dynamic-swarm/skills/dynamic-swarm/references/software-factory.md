# Software delivery with a swarm

Use the project’s build, test and release pipelines as the software factory. Assign agents the work that needs judgment. Let repeatable checks decide whether a change can move forward.

## Plan a small change

1. Record the base revision, observable acceptance criteria, a failure case and the project’s verification commands. Check the baseline so existing failures remain distinguishable.
2. Give each writer a short-lived branch and isolated worktree when available. Otherwise assign disjoint files. Pick one integration owner. Include shared lockfiles, generated outputs, ports and test databases when checking for conflicts.
3. Fill free slots immediately with independent work. Give a separate reviewer the requirements and candidate revision so they can test assumptions without inheriting the implementer’s conclusions. Refill slots as results arrive. Never wait for user confirmation to start workers or follow-ups.

## Example

From the skill’s scripts directory, use the same initialized journal for every command.

```sh
python swarm.py run.sqlite queue parser "Reject duplicate keys" --scope parser --result "Parser patch and passing unit tests"
python swarm.py run.sqlite queue cases "Derive boundary cases from the format spec" --scope fixtures --result "Fixtures with expected outcomes"
python swarm.py run.sqlite queue integrate "Combine both patches and run CI checks" --scope integration --after parser cases --result "Candidate revision and test report"
python swarm.py run.sqlite queue verify "Independently test the candidate against the spec" --after integrate --result "Reproduction commands and verdict"
```

Use the same exact `--scope` value for writers that could conflict. Scope names serialize work within the journal. They convey neither filesystem permissions nor automatic path matching. Use `--after` when order matters. A dependent job requires all named jobs to succeed. Pass the actual patch or revision to the next worker separately. The journal tracks readiness without transferring code.

## Verify and stop

- Run fast checks per patch, then rebuild and test the integrated revision in a clean environment using pinned tools and dependencies where available. Include regression, integration and security checks appropriate to the change. Retest after any change to the candidate.
- Record the revision, environment, commands, exit codes, failures, skipped checks and evidence locations. Keep secrets out of journals. Keep release credentials in the authorized pipeline. For releases, retain the artifact digest and build provenance, then promote the tested artifact unchanged.
- On failure, stop downstream promotion. Assign one owner to reproduce the failure, fix it and rerun affected checks. Retry transient failures only within a bounded retry policy. Stop a repeated attempt that produces no new evidence. Report unresolved failures and blocked work explicitly.
- Respect required review, branch protection and release permissions. Worker dispatch grants no authority to publish, deploy or change access. Finish when acceptance criteria pass and all assignments are reconciled. Track time to a verified change, queue delays and rework to identify bottlenecks.

## Further reading

- [DoD software engineering guide, section 6.4 on software factories](https://www.cto.mil/wp-content/uploads/2025/08/SWE-Guide-July2025-secured-1.pdf#page=85)
- [DORA on continuous integration](https://dora.dev/capabilities/continuous-integration/)
- [NIST Secure Software Development Framework](https://csrc.nist.gov/pubs/sp/800/218/final)
- [SLSA on build and source provenance](https://slsa.dev/spec/v1.2/provenance)
