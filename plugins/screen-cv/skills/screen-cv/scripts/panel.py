"""Offline manifest, assignment and ballot utilities. Python 3.9+, standard library."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys


def fail(message):
    raise ValueError(message)


def unique_keys(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            fail(f"duplicate JSON key: {name}")
        result[name] = value
    return result


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"),
                      object_pairs_hook=unique_keys, parse_constant=fail)


def keys(record, required):
    if not isinstance(record, dict) or set(record) != set(required.split()):
        fail(f"expected exactly these fields: {required}")


def nonempty(value, label):
    if not isinstance(value, str) or not value.strip():
        fail(f"{label} must contain text")


def digest(value, label):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        fail(f"{label} must be a lowercase SHA-256 hex digest")


def fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def file_hash(path):
    checksum = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def assignments(seed, reviewers):
    nonempty(seed, "seed")
    if not isinstance(reviewers, list) or not reviewers:
        fail("reviewers must be a nonempty list")
    seen = set()
    for reviewer in reviewers:
        if not isinstance(reviewer, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", reviewer):
            fail("use a neutral reviewer ID with 1 to 100 ASCII letters, digits, dots, dashes or underscores")
        if reviewer.lower() in seen:
            fail(f"duplicate reviewer: {reviewer}")
        seen.add(reviewer.lower())
    ranked = sorted(reviewers, key=lambda r: (fingerprint(["order-v1", seed, r]), r))
    start = int(fingerprint(["first-v1", seed])[-1], 16) % 2
    return {r: ("AB", "BA")[(i + start) % 2] for i, r in enumerate(ranked)}


def prepare(manifest):
    keys(manifest, "run role phase posting rubric arms seed reviewers")
    nonempty(manifest["run"], "run")
    nonempty(manifest["role"], "role")
    phase = manifest["phase"]
    if phase not in ("screen", "development", "holdout"):
        fail("phase must be screen, development or holdout")
    digest(manifest["posting"], "posting")
    digest(manifest["rubric"], "rubric")
    arms = manifest["arms"]
    keys(arms, "A B" if phase == "holdout" else "A")
    for arm, checksum in arms.items():
        digest(checksum, arm)
    if len(set(arms.values())) != len(arms):
        fail("paired versions must have distinct hashes")
    roster = assignments(manifest["seed"], manifest["reviewers"])
    scope = fingerprint(manifest)
    tickets = []
    for reviewer, order in roster.items():
        for slot, arm in enumerate(order if phase == "holdout" else "A", 1):
            tickets.append({"reviewer": reviewer, "slot": slot, "arm": arm,
                            "ticket": fingerprint(["panel-v1", scope, reviewer, slot])})
    return {"scope": scope, "tickets": tickets}


def outcome(yes, completed):
    if not completed:
        return "UNASSESSABLE"
    return "ADVANCE" if 2 * yes > completed else "DECLINE"


def summarize_arm(counts):
    yes, no = counts["ADVANCE"], counts["DECLINE"]
    completed = yes + no
    missing = counts["missing"]
    unavailable = counts["unavailable"]
    threshold = completed // 2 + 1
    switches = None
    if completed:
        switches = yes - threshold + 1 if yes >= threshold else threshold - yes
    def possibilities(additional):
        total = completed + additional
        return sorted({outcome(yes, total), outcome(yes + additional, total)})
    return {"planned": completed + missing + unavailable, "completed": completed, "advance": yes,
            "decline": no, "unavailable": unavailable, "missing": missing,
            "decision": outcome(yes, completed), "tied": bool(completed and yes == no),
            "minimum_completed_vote_switches_to_reverse": switches,
            "outcomes_if_all_missing_vote": possibilities(missing),
            "outcomes_if_all_nonvoters_vote": possibilities(missing + unavailable)}


def validate_ballot(row):
    if not isinstance(row, dict):
        fail("each ballot must be an object")
    if row.get("status") == "unavailable":
        keys(row, "ticket status reason")
        nonempty(row["reason"], "unavailability reason")
        return "unavailable"
    keys(row, "ticket status blinded vote rationale cv_evidence job_evidence counterargument")
    if row["status"] != "locked" or row["blinded"] is not True:
        fail("a vote requires a locked, blinded ballot")
    if row["vote"] not in ("ADVANCE", "DECLINE"):
        fail("vote must be ADVANCE or DECLINE")
    for field in ("rationale", "cv_evidence", "job_evidence", "counterargument"):
        nonempty(row[field], field)
    return row["vote"]


def summarize(manifest, rows):
    plan = prepare(manifest)
    if not isinstance(rows, list):
        fail("ballot collection must be an array")
    tickets = {r["ticket"]: r for r in plan["tickets"]}
    votes = {}
    for row in rows:
        vote = validate_ballot(row)
        ticket = row["ticket"]
        if not isinstance(ticket, str) or ticket not in tickets:
            fail("unrecognized ticket for the frozen manifest")
        if ticket in votes:
            fail("duplicate ballot for a reviewer slot")
        votes[ticket] = vote
    reviewers = {r: {} for r in manifest["reviewers"]}
    arms = {arm: Counter() for arm in manifest["arms"]}
    for ticket, entry in tickets.items():
        vote = votes.get(ticket, "missing")
        reviewers[entry["reviewer"]][entry["arm"]] = vote
        arms[entry["arm"]][vote] += 1
    report = {"scope": plan["scope"], "run": manifest["run"], "role": manifest["role"],
              "phase": manifest["phase"], "arms": {a: summarize_arm(c) for a, c in arms.items()}}
    if len(arms) == 2:
        groups = {k: Counter() for k in ("AB", "BA", "all")}
        for pair in reviewers.values():
            order = "".join(pair)
            first, second = pair.values()
            decisions = ("ADVANCE", "DECLINE")
            if second in decisions and first not in decisions:
                fail("second-slot vote requires a locked first-slot vote")
            label = "incomplete"
            if first in decisions and second in decisions:
                label = pair["A"].lower() + "_to_" + pair["B"].lower()
            for group in (groups[order], groups["all"]):
                group["planned"] += 1
                group[label] += 1
        fields = ("planned", "incomplete", "advance_to_advance", "advance_to_decline",
                  "decline_to_advance", "decline_to_decline")
        report["paired_A_to_B"] = {order: {**{f: c[f] for f in fields},
                                           "complete": c["planned"] - c["incomplete"]}
                                   for order, c in groups.items()}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("hash", help="hash exact local file bytes").add_argument("files", nargs="+")
    assign = commands.add_parser("assign", help="preview coordinator-only counterbalanced orders")
    assign.add_argument("--seed", required=True)
    assign.add_argument("reviewers", nargs="+")
    commands.add_parser("prepare", help="create coordinator-only ticket map").add_argument("manifest")
    summary = commands.add_parser("summarize", help="validate and count locked ballots")
    summary.add_argument("manifest")
    summary.add_argument("ballots")
    args = parser.parse_args()
    try:
        if args.command == "hash":
            result = [{"path": path, "sha256": file_hash(path)} for path in args.files]
        elif args.command == "assign":
            result = assignments(args.seed, args.reviewers)
        elif args.command == "prepare":
            result = prepare(read_json(args.manifest))
        else:
            result = summarize(read_json(args.manifest), read_json(args.ballots))
        print(json.dumps(result, indent=2, ensure_ascii=True))
    except (ValueError, OSError) as exc:
        parser.exit(2, f"panel: {exc}\n")


if __name__ == "__main__":
    main()
