#!/usr/bin/env python3
"""Check that tracked YAML and CSV files parse.

YAML: must load with PyYAML (safe loader). CSV: every row must have the
same number of columns as the header. Exits 0 when there are no such files.
"""
import csv
import subprocess
import sys

import yaml


def tracked(*patterns: str) -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", *patterns], capture_output=True, text=True, check=True
    ).stdout
    return out.split()


def main() -> int:
    errors = 0
    yaml_files = tracked("*.yml", "*.yaml")
    csv_files = tracked("*.csv")

    for name in yaml_files:
        try:
            with open(name, encoding="utf-8") as fh:
                list(yaml.safe_load_all(fh))
        except Exception as exc:  # report every bad file, not just the first
            print(f"{name}: YAML error: {exc}")
            errors += 1

    for name in csv_files:
        try:
            with open(name, encoding="utf-8", newline="") as fh:
                rows = list(csv.reader(fh))
        except Exception as exc:
            print(f"{name}: CSV error: {exc}")
            errors += 1
            continue
        if not rows:
            continue
        width = len(rows[0])
        for i, row in enumerate(rows[1:], start=2):
            if row and len(row) != width:
                print(f"{name}:{i}: expected {width} columns, found {len(row)}")
                errors += 1

    print(
        f"Checked {len(yaml_files)} YAML and {len(csv_files)} CSV file(s); "
        f"{errors} problem(s)."
    )
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
