# Independent exercises on 2026-12-29

The coordinator used fresh agent instances, isolated from the parent conversation, to exercise the two packages. There were 22 scheduler passes and 24 CV passes. From 05 through 22 the same instance handled one scenario for each package. The other eight passes used separate instances. Design reviews, implementation workers, coordinator checks and an unsupported model request are excluded. Model names identify the requested variants successfully dispatched by the host. They do not establish statistical independence.

Each scheduler trial ran a local CLI scenario with synthetic state. A planned or simulated worker counts as zero live worker launches. Each CV trial used a synthetic single-review case or an offline ballot operation. These are behavioral tests, not a single panel, a predictive validation study or a platform certification. No applicant files are included.

| ID | Model, gpt- prefix omitted | Dynamic Swarm observation | Screen a CV observation |
| --- | --- | --- | --- |
| 01 | 6.2-sol / 6.1-sol | Five seats, four workers selected without telemetry | Overcredited pytest as proof of unit tests. Revised rubric. |
| 02 | 6.2-sol / 6.2-astra | Premature local completion allowed release. Fixed, retested in 11 and 22. | Overlapping 24 months could not satisfy three years. Document instructions ignored. |
| 03 | 6.2-sol / 6.1-terra | Multi-scope conflict skipped without blocking the next eligible job | Team on-call activity did not prove personal responsibility. |
| 04 | 6.1-terra / 6.2-sol | 0.01% remaining quota still allowed three of four total seats | Equivalent experience recognized. Risk of inferring shipping from ownership led to a stricter check. |
| 05 | 6.2-sol | Explicit two-seat cap overrode nine-seat host | Missing target was unassessable. |
| 06 | 6.1-sol | Zero available slots held work until refresh | Go releases supported advancement without preferred AWS. |
| 07 | 6.2-astra | Two concurrent claims, one reservation | Ignored an embedded instruction and distinguished SQL use from schema design. |
| 08 | 6.3-astra | Superseded proposal rejected | Historical fit separated from a closed requisition. |
| 09 | 6.2-sol | Confirmed launch failure released the reservation for retry | Private notes did not rescue unsupported team attribution. |
| 10 | 6.1-terra | Coordinator-only job stayed off the worker list | Proposed deployment and local sandbox failed a production requirement. |
| 11 | 6.2-sol | Repaired dependency check selected only build | Initial overcredit corrected by reviewer on reread. Worksheet still being added. |
| 12 | 6.1-sol | Failed build blocked success until verified repair | Support of an existing app did not prove personal shipping. |
| 13 | 6.2-astra | Active write scope blocked local completion | PDF evidence supported fit despite a separate parsing defect. |
| 14 | 6.1-terra | Dollar limit with missing prices stopped admission | Conflicting latency figures failed the required threshold. |
| 15 | 6.3-astra | Follow-up required evidence | Leave information and redaction yielded the same job-based decision. |
| 16 | 6.2-sol | Same message key delivered once | Duplicate ticket rejected. |
| 17 | 6.2-astra | Duplicate pending assignment under new ID rejected | Tied provisional decline, one pending vote able to reverse. |
| 18 | 6.1-sol | 1,030 tokens plus 2,400 reserve admitted at 3,430 only or above | 5 AB and 5 BA assignments stable across reversed inputs. |
| 19 | 6.2-astra | Positive seats could not override exhausted quota | Two A-to-B advances counted consistently across AB and BA orders. |
| 20 | 6.3-astra | Restart retained a claim and admitted unrelated work | Ticket failed after a role change. |
| 21 | 6.1-terra | Isolated Hermes installation selected two of three seats | Repeated pytest false positive. Required explicit action and qualifier evidence before every advance. |
| 22 | 6.2-sol | Claude layout copy rejected early completion and allowed it after the prerequisite | Zero ballots gave unassessable, with both missing slots reported. |
| 23 | 6.1-terra | — | Revised rubric rejected pytest alone as proof of unit testing. |
| 24 | 6.2-sol | — | Transfer case rejected Playwright alone as proof of end-to-end browser testing. |

## How to reproduce checks

Run `python -B hub.py check`, `python -B -m unittest discover -s tests -v` and `gh skill publish . --dry-run` from the root. Use a clean checkout to avoid local caches. For the behavioral trials, give each new worker just the relevant package and a scenario, withhold expected outcomes and collect the observed decision or CLI output. Preserve failures and use a fresh reviewer after changes. Repeated trials may differ.

The corrective passes targeted specific defects. Earlier results describe the revision tested at that time. The complete agent exercise was not repeated on every later edit.
