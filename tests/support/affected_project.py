"""Copy the small project the affected-test tests run on into a git repo."""

import os
import shutil
import subprocess
from pathlib import Path

PROJECT = Path(__file__).parents[1] / "cli" / "affected_project" / "repo"


def git(repo: Path, *args: str) -> str:
    """Run git with no user or system configuration and return its output."""
    identity = ["-c", "user.name=T", "-c", "user.email=t@example.com"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(
        ["git", "-C", str(repo), *identity, *args],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    ).stdout.strip()


def copy_project(root: Path) -> None:
    """Commit a copy of the project, with 50 files in `pages/`, to a repo at `root`."""
    shutil.copytree(PROJECT, root, ignore=shutil.ignore_patterns("__pycache__"))
    (root / "gitignore").rename(root / ".gitignore")
    (root / "pages").mkdir()
    for number in range(50):
        (root / "pages" / f"{number:02}.txt").write_text("page\n", encoding="utf-8")
    git(root, "init", "-q")
    git(root, "add", "--all")
    git(root, "commit", "-q", "-m", "Start")
