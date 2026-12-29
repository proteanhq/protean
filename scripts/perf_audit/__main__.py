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
from pathlib import Path
from typing import Any

from .report import compare, render, summarise
from .run import run, run_at_rest
from .scenarios import SCENARIOS, URLS

OUT = Path(__file__).resolve().parents[2] / ".perf-audit"


Job = tuple[str, str, Callable[..., dict[str, Any]], tuple[Any, ...]]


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


def _jobs(args: argparse.Namespace) -> list[Job]:
    """Return the name, the backend, the function and its arguments of each run."""
    backends = args.backend or ["memory", "sqlite", "postgresql"]
    urls = {"postgresql": args.postgresql, "redis": args.redis}
    jobs: list[Job] = []
    for index, spec in enumerate(SCENARIOS):
        name = f"{spec.name}, by {spec.axis}"
        if not args.only or args.only.lower() in name.lower():
            jobs += [
                (name, backend, run, (index, backend, urls))
                for backend in spec.backends
                if backend in backends
            ]
    if not args.only:
        jobs += [
            ("Engine at rest", backend, run_at_rest, (backend, stream, urls))
            for backend, stream in (
                ("sqlite", False),
                ("postgresql", False),
                ("postgresql", True),
            )
            if backend in backends
        ]
    return jobs


def in_own_process(job: Job) -> dict[str, Any]:
    """Return the result of *job*, or an error when its process ends early."""
    name, backend, function, arguments = job
    context = multiprocessing.get_context("spawn")
    try:
        with ProcessPoolExecutor(1, context) as pool:
            return pool.submit(function, *arguments).result()
    except BrokenProcessPool:
        error = (
            "The process ended before it returned a result. It may have left a "
            "database whose name starts with perf_audit_."
        )
        return {"scenario": name, "backend": backend, "error": error, "seconds": 0.0}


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
    try:
        results = run_all(_jobs(args), args.jobs)
    except KeyboardInterrupt:
        print("Stopped. The previous report is unchanged.", file=sys.stderr)
        return 130
    print(_write(results, args.out))
    return 1 if any("error" in result for result in results) else 0


if __name__ == "__main__":
    sys.exit(main())
