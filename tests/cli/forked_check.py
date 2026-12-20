"""Run ``protean check`` in a forked process that has Protean loaded already."""

import multiprocessing
import os
import sys
from pathlib import Path
from typing import NamedTuple

# Importing these takes most of the time of a ``protean check`` on a small domain.
# The fork server imports them once. It loads no domain, so each check starts clean.
_PRELOAD = [
    "protean.cli",
    "protean.adapters.broker.inline",
    "protean.adapters.broker.redis",
    "protean.adapters.broker.redis_pubsub",
    "protean.adapters.cache.memory",
    "protean.adapters.database.elasticsearch",
    "protean.adapters.database.memory",
    "protean.adapters.database.sqlalchemy",
    "protean.adapters.event_store.memory",
    "protean.adapters.event_store.sql",
]


class CheckRun(NamedTuple):
    returncode: int | None
    stdout: str
    stderr: str


def run_check(domain: Path, output: Path) -> CheckRun:
    """Run ``protean check -d <domain> -f json`` in its own process.

    The process writes its output to files in the folder *output*.
    """
    # Windows has no fork server, so each check there loads Protean again.
    if "forkserver" in multiprocessing.get_all_start_methods():
        context = multiprocessing.get_context("forkserver")
        context.set_forkserver_preload(_PRELOAD)
    else:
        context = multiprocessing.get_context("spawn")
    stdout, stderr = output / "stdout.txt", output / "stderr.txt"
    process = context.Process(target=_check, args=(str(domain), stdout, stderr))
    process.start()
    process.join()
    return CheckRun(
        process.exitcode,
        stdout.read_text(encoding="utf-8"),
        stderr.read_text(encoding="utf-8"),
    )


def _check(domain: str, stdout: Path, stderr: Path) -> None:
    for path, stream in ((stdout, sys.stdout), (stderr, sys.stderr)):
        with path.open("wb") as file:
            os.dup2(file.fileno(), stream.fileno())
    # No bytecode: the assets load as file-backed modules, and a ``__pycache__``
    # beside them would land in the shipped pack.
    sys.dont_write_bytecode = True
    os.environ.pop("PROTEAN_DOMAIN", None)
    sys.argv = ["protean", "check", "-d", domain, "-f", "json"]

    from protean.cli import app

    app()
