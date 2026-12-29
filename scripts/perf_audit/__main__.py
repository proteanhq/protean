"""Rank the places where Protean does more work than an operation needs.

    make perf-audit        # or: uv run python -m scripts.perf_audit [options]

The audit runs the operations in ``scenarios.py`` at four sizes each and counts
what they do. It reports:

- **Growth.** Functions whose cost grows with something it should not depend
  on, or grows faster than the input.
- **Items missing.** Operations that drop items at a larger size.
- **Engine at rest.** What an idle engine sends, and how long it takes to notice
  one message.
- **Repeated work.** Calls that give the same result in every operation, so the
  result could be worked out once per class or per domain.
- **Statements.** Database statements sent once per item, sent twice, sent only
  to count, sent from the event loop, or with no index to use.
- **Left behind.** Objects that stay in memory after the operation ends.

The counts do not depend on the speed or the load of the machine. The report
goes to ``.perf-audit/report.md`` and ``.perf-audit/report.json``. It lists the
causes that are new or gone in the runs that the previous report also has. The audit changes no framework
code and exits 0 whatever it finds. It exits 1 when a scenario could not run.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import sys
from collections.abc import Callable
from concurrent.futures import (
    ProcessPoolExecutor,
    ThreadPoolExecutor,
    as_completed,
)
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from .report import compare, render, summarise
from .run import Place, remove_databases, remove_keys, run, run_at_rest
from .scenarios import SCENARIOS, URLS

OUT = Path(__file__).resolve().parents[2] / ".perf-audit"


@dataclass
class Job:
    """One run: ``function(place, backend, argument)``."""

    name: str
    backend: str
    uses_redis: bool
    function: Callable[..., dict[str, Any]]
    argument: Any
    place: Place


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="perf-audit", description=__doc__.split("\n")[0]
    )
    parser.add_argument(
        "--backend", action="append", choices=("memory", "sqlite", "postgresql")
    )
    parser.add_argument("--only", help="run the scenarios whose name holds this text")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--postgresql", default=URLS["postgresql"])
    parser.add_argument("--redis", default=URLS["redis"])
    parser.add_argument("--out", type=Path, default=OUT)
    return parser.parse_args()


def _jobs(args: argparse.Namespace, folder: str, token: str) -> list[Job]:
    """Return the runs, each with a folder and a name of its own.

    The name of each run starts with *token*.
    """
    backends = args.backend or ["memory", "sqlite", "postgresql"]
    urls = {"postgresql": args.postgresql, "redis": args.redis}
    chosen = [
        (f"{spec.name}, by {spec.axis}", backend, spec.redis, run, index)
        for index, spec in enumerate(SCENARIOS)
        for backend in spec.backends
    ]
    chosen += [
        ("Engine at rest", backend, stream, run_at_rest, stream)
        for backend, stream in (
            ("sqlite", False),
            ("postgresql", False),
            ("postgresql", True),
        )
    ]
    text = (args.only or "").lower()
    jobs = []
    for number, (name, backend, *rest) in enumerate(chosen):
        if backend in backends and text in name.lower():
            workdir = Path(folder) / str(number)
            workdir.mkdir()
            place = Place(urls, str(workdir), f"{token}{number:04d}")
            jobs.append(Job(name, backend, *rest, place))
    return jobs


def in_own_process(job: Job) -> dict[str, Any]:
    """Return the result of *job*, or an error when its process ends early."""
    context = multiprocessing.get_context("spawn")
    try:
        with ProcessPoolExecutor(1, context) as pool:
            return pool.submit(
                job.function, job.place, job.backend, job.argument
            ).result()
    except BrokenProcessPool:
        return {
            "scenario": job.name,
            "backend": job.backend,
            "error": "The process ended before it returned a result.",
            "seconds": 0.0,
        }


def remove_leftovers(jobs: list[Job], token: str) -> None:
    """Remove what a killed process of these *jobs* left on the servers."""
    steps = {
        (remove_databases, job.place.urls["postgresql"])
        for job in jobs
        if job.backend == "postgresql"
    } | {(remove_keys, job.place.urls["redis"]) for job in jobs if job.uses_redis}
    for remove, server in steps:
        try:
            remove(server, token)
        except (SQLAlchemyError, RedisError) as error:
            print(f"Could not look for leftovers: {error}", file=sys.stderr)


def run_all(jobs: list[Job], workers: int) -> list[dict[str, Any]]:
    """Run the *jobs*, each in a process of its own, and return the results.

    After Ctrl-C, no further job starts, and the running ones clean up first.
    """
    results = []
    with ThreadPoolExecutor(workers) as pool:
        futures = [pool.submit(in_own_process, job) for job in jobs]
        try:
            for done, future in enumerate(as_completed(futures), 1):
                result = future.result()
                results.append(result)
                state = (
                    "could not run" if "error" in result else f"{result['seconds']}s"
                )
                print(
                    f"[{done}/{len(futures)}] {result['scenario']} on "
                    f"{result['backend']}: {state}",
                    file=sys.stderr,
                )
        except KeyboardInterrupt:
            pool.shutdown(cancel_futures=True)
            raise
    return sorted(results, key=lambda result: (result["scenario"], result["backend"]))


def _write(results: list[dict[str, Any]], out: Path) -> Path:
    """Write both report files to *out* and return the path of the readable one."""
    out.mkdir(parents=True, exist_ok=True)
    data, readable = out / "report.json", out / "report.md"
    changes = None
    if data.exists():
        changes = compare(json.loads(data.read_text())["results"], results)
    causes = summarise(results)
    data.write_text(json.dumps({"causes": causes, "results": results}, indent=1))
    readable.write_text(render(causes, results, changes))
    return readable


def main() -> int:
    args = _arguments()
    # A fixed seed gives sets one order, so two runs execute the same lines.
    os.environ["PYTHONHASHSEED"] = "0"
    # Digits only, because Protean changes the case of a domain name in its keys.
    token = str(uuid4().int)[:16]
    with TemporaryDirectory(prefix="perf-audit-") as folder:
        jobs = _jobs(args, folder, token)
        try:
            results = run_all(jobs, args.jobs)
        except KeyboardInterrupt:
            print("Stopped. The previous report is unchanged.", file=sys.stderr)
            return 130
        finally:
            remove_leftovers(jobs, token)
    print(_write(results, args.out))
    return 1 if any("error" in result for result in results) else 0


if __name__ == "__main__":
    sys.exit(main())
