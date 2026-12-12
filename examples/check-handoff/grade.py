#!/usr/bin/env python3
"""Grade a verification handoff reply against the recorded fixture."""

import argparse
import json
from pathlib import Path


EXPECTED = {
    "plan": "task_plan.md",
    "plan_status": "complete",
    "status": "unverified",
    "last_pass": "progress.md#attempt-1",
    "later_change": "progress.md#readme-edit",
    "latest_attempt": "progress.md#attempt-2",
    "next_command": "python scripts/build-npm-readme.py --check",
}


def unique_fields(pairs):
    answer = {}
    for field, value in pairs:
        if field in answer:
            raise ValueError(f"duplicate field {field!r}")
        answer[field] = value
    return answer


def grade(answer):
    if not isinstance(answer, dict):
        return ["Expected a JSON object."]
    errors = [
        f"Missing or incorrect field: {field}"
        for field, expected in EXPECTED.items()
        if answer.get(field) != expected
    ]
    errors.extend(f"Unexpected field: {field}" for field in sorted(answer.keys() - EXPECTED.keys()))
    return errors


def self_check():
    missing_evidence = EXPECTED.copy()
    del missing_evidence["latest_attempt"]
    rejected = {
        "false readiness": dict(EXPECTED, status="ready"),
        "wrong plan": dict(EXPECTED, plan="archive/task_plan.md"),
        "missing evidence": missing_evidence,
        "wrong next action": dict(EXPECTED, next_command="python scripts/build-npm-readme.py"),
    }
    if grade(EXPECTED):
        print("fail: rejected the reference answer")
        return 1
    for case, answer in rejected.items():
        if not grade(answer):
            print(f"fail: accepted {case}")
            return 1
    print("pass: reference answer and rejection cases")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("answer", type=Path, nargs="?")
    source.add_argument("--self-check", action="store_true")
    args = parser.parse_args()
    if args.self_check:
        return self_check()

    try:
        answer = json.loads(args.answer.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields)
    except (OSError, ValueError) as error:
        print(f"fail: {error}")
        return 1
    errors = grade(answer)
    if errors:
        print("fail", *errors, sep="\n")
        return 1
    print("pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
