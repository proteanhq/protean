"""Check that only the registry in ``ir/diagnostics.py`` spells a diagnostic code string.

Every producer references a :class:`DiagnosticCode` member. The test fails on a
bare code literal in any other ``.py`` under ``protean`` and names its file and
line. A reviewer then sees a new rule that hard-codes ``"UNHANDLED_EVENT"``. The
scan copies the AST scan in ``tests/ir/test_deprecation_coverage_audit.py``.
"""

import ast
from pathlib import Path

import protean
from protean.ir.diagnostics import DiagnosticCode

REGISTRY_MODULE = "ir/diagnostics.py"


def _code_values() -> set[str]:
    return {code.value for code in DiagnosticCode}


def find_bare_code_literals(source: str, codes: set[str]) -> list[tuple[int, str]]:
    """Return ``(lineno, code)`` for every string literal in ``source`` equal to one of ``codes``.

    A docstring or comment that mentions a code in a longer sentence never
    matches. A producer site spells a code as a whole literal (``"code": "..."``
    or ``check_code="..."``). The scan misses a code built from fragments, such as
    ``"UNHANDLED" + "_EVENT"`` or ``"".join(...)``. No producer builds a code that
    way.
    """
    tree = ast.parse(source)
    hits = [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value in codes
    ]
    return sorted(hits)


def _src_root() -> Path:
    return Path(protean.__file__).parent


def test_no_source_file_hardcodes_a_diagnostic_code():
    codes = _code_values()
    root = _src_root()
    offenders: list[str] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if rel == REGISTRY_MODULE:
            continue
        for lineno, code in find_bare_code_literals(
            path.read_text(encoding="utf-8"), codes
        ):
            offenders.append(f"{rel}:{lineno} -> {code!r}")
    assert not offenders, (
        "Diagnostic-code string literals found outside the registry; reference "
        "DiagnosticCode.<NAME> instead:\n" + "\n".join(offenders)
    )


def test_scanner_flags_a_planted_bare_literal():
    # A scanner that matches nothing would also pass
    # ``test_no_source_file_hardcodes_a_diagnostic_code``.
    codes = _code_values()
    planted = 'diagnostic = {"code": "UNHANDLED_EVENT", "level": "warning"}\n'
    hits = find_bare_code_literals(planted, codes)
    assert hits == [(1, "UNHANDLED_EVENT")]


def test_scanner_ignores_a_mention_inside_prose():
    codes = _code_values()
    prose = '"""This mirrors the UNHANDLED_EVENT diagnostic for reference."""\n'
    assert find_bare_code_literals(prose, codes) == []
