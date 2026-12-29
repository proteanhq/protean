"""Group the findings by cause and write them as Markdown."""

from __future__ import annotations

from collections import defaultdict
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


def _name(cause: str) -> str:
    """Return the cause without its line number, which moves with every edit."""
    head, _, rest = cause.partition(":")
    line, _, name = rest.partition(" ")
    return f"{head} {name}" if line.isdigit() else cause


def render(
    causes: list[dict[str, Any]],
    results: list[dict[str, Any]],
    known: set[tuple[str, str]] | None,
) -> str:
    """Return the report. *known* holds the causes of the previous report."""
    failed = [result for result in results if "error" in result]
    out = ["# Performance audit", ""]
    out += [f"{len(results) - len(failed)} runs, {len(causes)} causes.", ""]
    if known is not None:
        out += _changes(causes, known)
    out += _start_here(causes)
    for kind, title in SECTIONS.items():
        rows = [_cause_row(cause, known) for cause in causes if cause["kind"] == kind]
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
        f"| {result['delivery_ms'] or 0:.1f} | {result['held_up_ms'] / 1000:.1f} |"
        for result in results
        if "rate" in result
    ]
    head = [
        "| Engine | Backend | Statements a second when idle | Median delivery in ms | Wait behind a failure in s |",
        "|---|---|---|---|---|",
    ]
    return ["## Engine at rest", "", *head, *rows, ""] if rows else []


def _changes(causes: list[dict[str, Any]], known: set[tuple[str, str]]) -> list[str]:
    now = {(cause["kind"], cause["cause"]) for cause in causes}
    gone = sorted(known - now)
    lines = [
        f"Since the previous report: {len(now - known)} new, {len(gone)} gone.",
        "",
    ]
    lines += [f"- Gone, {kind}: `{cause}`" for kind, cause in gone]
    return [*lines, ""] if gone else lines


def _cause_row(cause: dict[str, Any], known: set[tuple[str, str]] | None) -> str:
    worst = cause["worst"]
    is_new = known is not None and (cause["kind"], cause["cause"]) not in known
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
