"""Group the findings by cause and write them as Markdown."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

SECTIONS = {
    "items missing": "Items dropped with no error",
    "over its statement budget": "Operations that send over twice the statements they need",
    "statement per item": "Statements sent once per item",
    "duplicate statement": "Statements sent twice with the same values",
    "count after select": "Counts sent after a select",
    "blocks the event loop": "Calls that block the event loop",
    "no usable index": "Reads with no usable index (PostgreSQL)",
    "done twice": "Work done twice inside one operation",
    "cache never read": "Caches that are filled and never read",
    "waits": "Operations that sleep or wait for a lock",
    "busy at rest": "Engines that stay busy with no work",
    "held up by a failure": "Messages held up by a failing one",
    "slow at low load": "Slow delivery to an idle engine",
    "no index for the order": "Reads that sort every match (PostgreSQL)",
    "grows faster than its input": "Cost that grows faster than its input",
    "grows with unrelated size": "Cost that grows with something unrelated",
    "c-code growth": "Time growth inside C code",
    "repeated work": "Work that gives the same result every time",
    "left behind": "Objects left in memory",
}


# Rows shown for each kind, and causes for each kind in the first list.
ROWS = 25
TOP = 3


def summarise(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return one entry per kind and cause, widest and costliest first."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for result in results:
        for finding in result.get("findings", []):
            groups[finding["kind"], _name(finding["cause"])].append(finding)
    causes = []
    for (kind, cause), findings in groups.items():
        # One function can show up twice in a scenario, under two callers.
        by_run: dict[tuple[str, str], float] = defaultdict(float)
        for finding in findings:
            by_run[finding["scenario"], finding["backend"]] += finding["share"]
        shares = [min(1.0, share) for share in by_run.values()]
        worst = max(findings, key=lambda finding: finding["share"])
        causes.append(
            {
                "kind": kind,
                "cause": cause,
                "at": worst["cause"],
                "worst_share": max(shares),
                "score": sum(shares),
                "runs": len(shares),
                "backends": sorted({finding["backend"] for finding in findings}),
                "worst": worst,
                "scenarios": sorted({finding["scenario"] for finding in findings}),
            }
        )
    return sorted(
        causes, key=lambda cause: (-cause["score"], -cause["runs"], cause["cause"])
    )


@dataclass
class Changes:
    """The kinds and causes that differ in the runs that two reports share."""

    new: set[tuple[str, str]]
    gone: set[tuple[str, str]]
    runs: int


def compare(before: list[dict[str, Any]], after: list[dict[str, Any]]) -> Changes:
    """Return what changed between two lists of results.

    Only the runs that finished in both count, so a scenario that failed or was
    left out does not make its causes look fixed.
    """

    def finished(results: list[dict[str, Any]]) -> dict[tuple[str, str], Any]:
        return {(r["scenario"], r["backend"]): r for r in results if "error" not in r}

    old, new = finished(before), finished(after)
    shared = old.keys() & new.keys()

    def causes(runs: dict[tuple[str, str], Any]) -> set[tuple[str, str]]:
        return {
            (finding["kind"], _name(finding["cause"]))
            for run in shared
            for finding in runs[run]["findings"]
        }

    return Changes(causes(new) - causes(old), causes(old) - causes(new), len(shared))


def _name(cause: str) -> str:
    """Return the cause without its line number, which moves with every edit."""
    head, _, rest = cause.partition(":")
    line, _, name = rest.partition(" ")
    return f"{head} {name}" if line.isdigit() else cause


def render(
    causes: list[dict[str, Any]],
    results: list[dict[str, Any]],
    changes: Changes | None,
) -> str:
    """Return the report. *changes* compares it with the previous one."""
    failed = [result for result in results if "error" in result]
    out = ["# Performance audit", ""]
    out += [f"{len(results) - len(failed)} runs, {len(causes)} causes.", ""]
    if failed:
        out += [f"**Failed runs: {len(failed)}.** The errors are at the end.", ""]
    if changes:
        out += _changes(changes)
    out += _start_here(causes)
    for kind, title in SECTIONS.items():
        rows = [_cause_row(cause, changes) for cause in causes if cause["kind"] == kind]
        if rows:
            out += [f"## {title}", "", *_CAUSE_HEAD, *rows[:ROWS], ""]
        if len(rows) > ROWS:
            out += [f"{len(rows) - ROWS} more are in `report.json`.", ""]
    out += [
        "## Every run",
        "",
        "The numbers run from the smallest size to the largest.",
        "",
        *_RUN_HEAD,
    ]
    out += [_run_row(result) for result in results if "lines" in result]
    out.append("")
    out += _rest_table(results)
    for result in failed:
        out += [f"## Failed: {result['scenario']} on {result['backend']}", ""]
        out += ["```", result["error"].strip(), "```", ""]
    return "\n".join(out)


_CAUSE_HEAD = [
    "| Cause | Worst case | Share there | Runs | Detail |",
    "|---|---|---|---|---|",
]
_RUN_HEAD = [
    "| Operation | Backend | Expected | Lines | Statements | CPU in microseconds |",
    "|---|---|---|---|---|---|",
]


def _start_here(causes: list[dict[str, Any]]) -> list[str]:
    """Return the costliest causes of each kind, most serious kind first."""
    out = ["## Start here", ""]
    for kind, title in SECTIONS.items():
        top = [cause for cause in causes if cause["kind"] == kind][:TOP]
        if top:
            out.append(f"- **{title}:** " + "; ".join(f"`{c['at']}`" for c in top))
    return [*out, ""]


def _rest_table(results: list[dict[str, Any]]) -> list[str]:
    rows = [
        f"| {result['scenario']} | {result['backend']} | {result['rate']:.1f} "
        f"| {_number(result['delivery_ms'])} "
        f"| {_number(result['held_up_ms'], 1000)} |"
        for result in results
        if "rate" in result
    ]
    head = [
        "| Engine | Backend | Statements a second when idle | Median delivery in ms | Wait behind a failure in s |",
        "|---|---|---|---|---|",
    ]
    return ["## Engine at rest", "", *head, *rows, ""] if rows else []


def _number(value: float | None, divisor: int = 1) -> str:
    return "never" if value is None else f"{value / divisor:.1f}"


def _changes(changes: Changes) -> list[str]:
    counts = f"{len(changes.new)} new, {len(changes.gone)} gone"
    lines = [
        f"In the {changes.runs} runs that the previous report also has: {counts}.",
        "",
    ]
    lines += [f"- Gone, {kind}: `{cause}`" for kind, cause in sorted(changes.gone)]
    return [*lines, ""] if changes.gone else lines


def _cause_row(cause: dict[str, Any], changes: Changes | None) -> str:
    worst = cause["worst"]
    is_new = changes is not None and (cause["kind"], cause["cause"]) in changes.new
    mark = "**New** " if is_new else ""
    share = f"{cause['worst_share']:.0%}" if cause["worst_share"] else ""
    detail = worst["detail"].replace("|", "\\|")
    return (
        f"| {mark}`{cause['at']}` | {worst['scenario']} on {worst['backend']} "
        f"| {share} | {cause['runs']} | {detail} |"
    )


def _run_row(result: dict[str, Any]) -> str:
    series = (result["lines"], result["statements"], result["cpu_us"])
    cells = " | ".join(", ".join(f"{value:,.0f}" for value in row) for row in series)
    return (
        f"| {result['scenario']} | {result['backend']} | {result['expect']} | {cells} |"
    )
