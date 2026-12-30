# Offline panel tools

[panel.py](../scripts/panel.py) uses Python 3.9 or later and the standard library. Run it from the skill directory. Commands read local inputs and write JSON to stdout. A validation error goes to stderr and exits with code 2 before any counts are reported. Keep manifests, paths, mapping, returns and vote text in authorized private storage. The helper does not instantiate reviewers.

## Freeze a role and allocate reviewers

```sh
python scripts/panel.py hash posting.txt rubric.txt version-one.pdf version-two.pdf
python scripts/panel.py assign --seed demo-1 r01 r02
python scripts/panel.py prepare manifest.json
python scripts/panel.py summarize manifest.json ballots.json
```

Hash the exact reviewer-visible files. Keep separate hashes for original source files if converted. For a multi-file rubric or posting, freeze its exact delivered serialization first. Use one manifest per role, phase and pass, including a unique run ID. Freeze reviewer IDs, seed, rubric and arm mapping before soliciting votes. Keep the stable ID of each actual reviewer in the private audit, including across disjoint holdouts. Use an opaque alias per reviewer in the helper. Check the crosswalk for agent reuse. A changed role, seed, roster or input hash invalidates the tickets.

The following paired example uses invented IDs and placeholder 64-digit hashes. For a single screen, use phase `screen` and only the A arm. Use `development` for a separate single-version developmental round. Use `holdout` for a blind paired comparison, including Compare mode. JSON files should be UTF-8.

```json
{
  "run": "example-01",
  "role": "synthetic-technician",
  "phase": "holdout",
  "posting": "1111111111111111111111111111111111111111111111111111111111111111",
  "rubric": "2222222222222222222222222222222222222222222222222222222222222222",
  "arms": {
    "A": "3333333333333333333333333333333333333333333333333333333333333333",
    "B": "4444444444444444444444444444444444444444444444444444444444444444"
  },
  "seed": "demo-1",
  "reviewers": ["r01", "r02"]
}
```

The assignment algorithm sorts reviewer IDs by the SHA-256 fingerprint of the JSON array `["order-v1",seed,id]` and breaks ties by ID. It alternates AB and BA from a seed-selected start. Fingerprints use ASCII-escaped compact JSON with sorted object keys. The low bit of the fingerprint of `["first-v1",seed]` selects AB for zero and BA for one. Every even roster balances exactly. With an odd roster, one order gets one extra reviewer. Input order has no effect on AB/BA allocation. The manifest fingerprint also binds the exact declared roster order.

Only the coordinator sees the output of `assign` and `prepare`. For each slot, send that reviewer its opaque ticket, neutral file, exact posting and rubric, plus its professional lens. Withhold the arm name, seed, other tickets, source filenames, peer votes and development history. Collect and timestamp the locked first return before releasing the second file. The ticket binds a return to this manifest, reviewer and position. It does not prove who authored it, that the file was correctly dispatched or that a reviewer was independent. Verify those facts against private dispatch records.

## Collect returns

Save returns as a JSON array. The example below shows one synthetic locked ballot and one unavailable slot. Replace each placeholder with the distinct ticket from `prepare` for the corresponding slot. The exact text in `cv_evidence` and `job_evidence` should include the source locator. For a material omission, identify the nearest visible evidence and the requirement it leaves unproven. Keep detailed interview probes and any separate readability preferences in the audit log.

```json
[
  {
    "ticket": "FIRST_REVIEWER_FIRST_SLOT_TICKET",
    "status": "locked",
    "blinded": true,
    "vote": "ADVANCE",
    "rationale": "The documented fixture repair matches the bench work expected on entry.",
    "cv_evidence": "Page 1, Lab role: ‘diagnosed and repaired three test fixtures’.",
    "job_evidence": "Required skills, item 2: ‘diagnose bench fixture failures’.",
    "counterargument": "The passage gives no example of a recurring fault."
  },
  {
    "ticket": "SECOND_REVIEWER_FIRST_SLOT_TICKET",
    "status": "unavailable",
    "reason": "Reviewer session ended before the file was reviewed."
  }
]
```

Set `blinded` to true only after confirming the ballot was isolated for its scheduled slot, including withholding version identity, peer votes and desired outcome. Preserve contaminated returns separately. Record the slot as unavailable with a reason or invalidate and rerun the affected panel under a new manifest. Extra fields, leaked arm/order metadata, an explicitly unblinded vote, unmatched tickets, duplicate slots, missing evidence and invalid decisions fail validation. The coordinator must inspect free text for leakage, quoted evidence, factual accuracy and compliance with the rubric. A second-slot vote requires a first-slot vote. Dispatch timestamps establish that the first vote was locked in time. Omit a return still outstanding. Explicitly log each unavailable slot, including a blocked second slot where applicable.

## Read the result

Each arm reports ADVANCE and DECLINE counts, completed, planned, explicitly unavailable and unresolved missing slots. Calculate vote fractions using completed votes and publish the actual and planned counts together. A strict majority of completed votes advances. A nonempty tie declines. Zero completed votes yields UNASSESSABLE. Report any partial-panel decision as provisional. An essential missing role input can make the role unassessable regardless of ballot arithmetic.

`minimum_completed_vote_switches_to_reverse` is the smallest number of observed votes that would have to change sides to reverse the observed decision, holding the completed denominator fixed. It is null for zero returns. `outcomes_if_all_missing_vote` gives the possible outcomes after all outstanding returns arrive, keeping declared unavailable slots empty. `outcomes_if_all_nonvoters_vote` additionally explores the hypothetical completion of unavailable slots. Neither assumes how a reviewer would vote.

`paired_A_to_B` reports all four transitions in the fixed A-to-B direction for each presentation order and the combined panel. Complete pairs and incomplete assignments have separate counts. Use complete pairs as the denominator for flips and unchanged votes. Single-arm totals include any valid first-only returns. Check whether the direction of change differs across orders and report the actual stratum sizes. These are judgments by the participating reviewers and cannot establish employer interview probabilities.
