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
goes to ``.perf-audit/report.md`` and ``.perf-audit/report.json``. It marks each
cause that the previous report did not have. The audit changes no framework
code and exits 0 whatever it finds. It exits 1 when a scenario could not run.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from .report import render, summarise
from .run import run, run_at_rest
from .scenarios import SCENARIOS, URLS

OUT = Path(__file__).resolve().parents[2] / ".perf-audit"


def main() -> int:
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
    args = parser.parse_args()

    backends = args.backend or ["memory", "sqlite", "postgresql"]
    work = [
        (index, backend)
        for index, spec in enumerate(SCENARIOS)
        for backend in spec.backends
        if backend in backends
        and (
            not args.only or args.only.lower() in f"{spec.name}, by {spec.axis}".lower()
        )
    ]
    urls = {"postgresql": args.postgresql, "redis": args.redis}
    results: list[dict[str, Any]] = []
    # A fixed seed gives sets one order, so two runs execute the same lines.
    os.environ["PYTHONHASHSEED"] = "0"
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(args.jobs, context, max_tasks_per_child=1) as pool:
        futures = [pool.submit(run, index, backend, urls) for index, backend in work]
        if not args.only:
            futures += [
                pool.submit(run_at_rest, backend, stream, urls)
                for backend, stream in (
                    ("sqlite", False),
                    ("postgresql", False),
                    ("postgresql", True),
                )
                if backend in backends
            ]
        for done, future in enumerate(as_completed(futures), 1):
            result = future.result()
            results.append(result)
            state = "could not run" if "error" in result else f"{result['seconds']}s"
            print(
                f"[{done}/{len(futures)}] {result['scenario']} on {result['backend']}: {state}",
                file=sys.stderr,
            )

    results.sort(key=lambda result: (result["scenario"], result["backend"]))
    args.out.mkdir(exist_ok=True)
    data = args.out / "report.json"
    previous = json.loads(data.read_text())["causes"] if data.exists() else None
    causes = summarise(results)
    known = (
        {(cause["kind"], cause["cause"]) for cause in previous} if previous else None
    )
    data.write_text(json.dumps({"causes": causes, "results": results}, indent=1))
    report = args.out / "report.md"
    report.write_text(render(causes, results, known))
    print(report)
    return 1 if any("error" in result for result in results) else 0


if __name__ == "__main__":
    sys.exit(main())
