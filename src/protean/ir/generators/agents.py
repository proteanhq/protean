"""Generator for the project ``AGENTS.md`` pack of hard rules.

Each rule forbids code that makes Protean raise an error-level diagnostic code from
:data:`protean.ir.diagnostics.REGISTRY`. The generator builds each rule only from the
registry's ``meaning``, ``rationale`` and ``fix`` fields. No rule text is written by
hand for one code. The file therefore stays correct when the registry changes.
"""

from __future__ import annotations

from protean.ir.diagnostics import REGISTRY, CodeMeta, DiagnosticCode

_SUMMARY = (
    "Hard rules for writing code in a Protean project. Protean raises an error "
    "when a rule below is broken, so do not write code that breaks one. Each "
    "rule ends with the diagnostic code Protean reports, in parentheses."
)


def _constraint_line(code: DiagnosticCode, meta: CodeMeta) -> str:
    """Render one error-level code as a "do not" bullet.

    ``meaning`` states the error condition, ``rationale`` says why it is an error,
    and ``fix`` says how to comply. The bullet ends with the code, so a reader can
    trace the rule back to the registry.
    """
    return (
        f"- **Do not** write code that causes this error: {meta.meaning} "
        f"{meta.rationale} To comply: {meta.fix} (`{code.value}`)"
    )


def generate_agents_md(*, version: str) -> str:
    """Build the ``AGENTS.md`` content for ``version``.

    Renders one "do not" rule for each error-level code in :data:`REGISTRY`, sorted
    by code name. Warning and info codes are left out. The function reads no
    timestamp and no IR. The same ``version`` therefore always gives byte-identical
    output.

    Args:
        version: The Protean version to stamp into the header.
    """
    error_codes = sorted(
        (code for code, meta in REGISTRY.items() if meta.level == "error"),
        key=lambda code: code.value,
    )
    lines: list[str] = [
        f"# Protean {version}",
        "",
        f"> {_SUMMARY}",
        "",
        "## Do not break these rules",
        "",
    ]
    lines.extend(_constraint_line(code, REGISTRY[code]) for code in error_codes)
    return "\n".join(lines) + "\n"
