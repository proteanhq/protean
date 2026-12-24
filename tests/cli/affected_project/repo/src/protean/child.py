import os
import sys
from pathlib import Path


def run_in_child(page: str) -> int:
    return len(Path(page).read_text(encoding="utf-8"))


def leave_at_once() -> None:
    os._exit(0)


if __name__ == "__main__":
    if "--exit" in sys.argv:
        leave_at_once()
    run_in_child("docs/child.md")
