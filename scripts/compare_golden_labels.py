"""Check that a rewritten Golden dataset keeps its original's labels: case ids, expected categories and difficulties.

A translation may change a case's text, never what it is labeled: the labels
were decided by hand. Both datasets must list the same cases in the same
order, each with the same expected category and difficulty. The script prints
any case that differs and exits 1, or exits 0 when every label is identical.

Compare the committed Golden dataset with its version at a git ref:

    python scripts/compare_golden_labels.py \\
        <(git show af8878d:suites/email-triage/golden_dataset.jsonl) \\
        suites/email-triage/golden_dataset.jsonl
"""

import json
import sys
from pathlib import Path
from typing import Any

USAGE = "usage: python scripts/compare_golden_labels.py ORIGINAL.jsonl REWRITTEN.jsonl"
TEXT_FIELDS = ("email", "expected_summary", "notes")


def read_cases(path: str) -> list[dict[str, Any]]:
    """The dataset's cases, in order. Read once: the path may be a pipe, such as `<(git show ...)`."""
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def label(case: dict[str, Any]) -> tuple[str, str, str]:
    """A case's id, expected category and difficulty, which the Golden dataset still names expected_difficulty."""
    return case["id"], case["expected_category"], case.get("difficulty", case.get("expected_difficulty"))


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(USAGE, file=sys.stderr)
        return 2
    original, rewritten = read_cases(argv[0]), read_cases(argv[1])

    differences = [
        f"  case {position}: {label(before)} → {label(after)}"
        for position, (before, after) in enumerate(zip(original, rewritten, strict=False), start=1)
        if label(before) != label(after)
    ]
    if len(original) != len(rewritten):
        differences.append(f"  {len(original)} cases → {len(rewritten)} cases")
    if differences:
        print("The labels differ (id, expected category, difficulty):", *differences, sep="\n")
        return 1

    print(f"{len(rewritten)} cases, in the same order, with identical ids, expected categories and difficulties.")
    for field in TEXT_FIELDS:
        changed = sum(before[field] != after[field] for before, after in zip(original, rewritten, strict=True))
        print(f"{field}: changed in {changed} of {len(rewritten)} cases.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
