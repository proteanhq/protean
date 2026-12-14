#!/usr/bin/env python3
"""Fail when a change adds a function to `complexipy-snapshot.json`.

The snapshot lists the functions that were over the cognitive complexity limit
when the check arrived, and no function is ever added to it. complexipy and the
`git diff` step in CI pass a snapshot entry that a change added at the
function's current complexity, so this script compares the snapshot at HEAD
with the one on the base commit:

    uv run python scripts/check_complexity_snapshot.py --base <base-snapshot>

It exits 1 and prints one line per function when HEAD lists a function (the
same file path and function name) that the base does not list, or lists one at
a higher complexity. A function that is missing at HEAD, or listed at a lower
number, passes. It exits 0 when the base file does not exist, because a base
commit from before the check has no snapshot to compare with.

The script reads only the two files it is given and runs no git command. CI
writes the base commit's snapshot to a file and passes its path.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

Key = tuple[str, str]


def load(path: Path) -> dict[Key, list[int]]:
    """Map each `(file path, function name)` to its complexities, highest first.

    A file can hold two functions with the same name, such as an overload or a
    nested function, so a key carries a list.
    """
    entries: dict[Key, list[int]] = defaultdict(list)
    for file_entry in json.loads(path.read_text(encoding="utf-8")):
        for function in file_entry["functions"]:
            key = (file_entry["path"], function["name"])
            entries[key].append(int(function["complexity"]))
    return {key: sorted(values, reverse=True) for key, values in entries.items()}


def offences(base: dict[Key, list[int]], head: dict[Key, list[int]]) -> list[str]:
    """Return one line per HEAD function that the base does not allow."""
    lines = []
    for key in sorted(head):
        allowed = base.get(key, [])
        for rank, value in enumerate(head[key]):
            if rank >= len(allowed):
                lines.append(_line(key, "not listed", value))
            elif value > allowed[rank]:
                lines.append(_line(key, str(allowed[rank]), value))
    return lines


def _line(key: Key, base_value: str, head_value: int) -> str:
    path, name = key
    return f"{path}: {name}: base {base_value}, HEAD {head_value}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--head", type=Path, default=Path("complexipy-snapshot.json"))
    args = parser.parse_args(argv)

    if not args.base.exists():
        print(
            "The base commit has no complexity snapshot, so there is nothing "
            "to compare with."
        )
        return 0

    lines = offences(load(args.base), load(args.head))
    if not lines:
        print("The snapshot adds no function and raises no listed complexity.")
        return 0

    print(
        "The snapshot lists these functions above the base commit. Split each "
        "function down to the complexity limit instead of listing it:"
    )
    for line in lines:
        print(f"  {line}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
