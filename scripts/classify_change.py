"""Decide whether a PR's change needs the full test suite.

    python3 scripts/classify_change.py --base HEAD^1 >> "$GITHUB_OUTPUT"

It compares the base commit with HEAD in the current git repository and prints
three lines for the `changes` job in ci.yml:

- `docs-only`: `true` when every changed file is one of these:
  - a page under docs/, mkdocs.yml, a changelog fragment, a migration guide entry,
    or the Markdown of a skill.
  - a Python file under src/protean/ or docs_src/ whose code is the same at
    both commits, so that only docstrings, comments or layout differ.
  - an added or edited test file, `test_*.py` under tests/.
- `tests`: the changed test files outside tests/docs/ and tests/dx/, which the
  `Docs lane` always runs, separated by spaces.
- `adapters`: `true` when a changed test file needs the adapter legs.

An empty change is not docs-only. Neither is a change to test files that comes with
nothing but changelog fragments.
"""

from __future__ import annotations

import argparse
import ast
import io
import re
import subprocess
import tokenize

DOCS = re.compile(
    r"docs/.+|mkdocs\.yml|changes/(migration/[^/]+/)?[^/]+\.md"
    r"|(src/protean/dx/pack|plugins/protean)/skills/.+\.md"
)
FRAGMENT = re.compile(r"changes/[^/]+\.md")
SOURCE = re.compile(r"(src/protean|docs_src)/.+\.py")
# Typer, MCP and FastAPI show these docstrings to users, and a skill ships its
# Python files as text.
SHOWN = re.compile(r"src/protean/(cli|mcp|server/observatory|dx/pack)/.+")
# The workflow passes these names to a shell, so the pattern allows no space or
# shell character. The conftest of affected_project clashes with the main one, and
# the files under tests/support/ are input for other tests.
TEST = re.compile(
    r"tests/(?!cli/affected_project/|support/)([A-Za-z0-9_]+/)*test_\w+\.py", re.ASCII
)
ALWAYS_RUN = ("tests/docs/", "tests/dx/")
ADAPTER_TEST = re.compile(
    r"mark\.(sqlite|postgresql|mssql|mysql|elasticsearch|redis|message_db|database"
    r"|eventstore|sa_provider|basic_storage|transactional)\b"
)
# mypy and coverage read these comments, and Python reads the `coding` one.
DIRECTIVE = re.compile(r"#\s*(type|pragma|mypy|pyright)\s*:|#.*coding[:=]")
LAYOUT = {
    tokenize.COMMENT,
    tokenize.NL,
    tokenize.NEWLINE,
    tokenize.INDENT,
    tokenize.DEDENT,
}


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args],
        check=True,
        capture_output=True,
        encoding="utf-8",
        errors="surrogateescape",  # A file can declare another encoding.
    ).stdout


def directives(source: str, docstring_lines: set[int]) -> list[tuple[int, int, str]]:
    """Return each comment that a tool reads, with its place among the code tokens.

    The place is the number of tokens before the comment's line and before the
    comment itself. Docstrings are left out of the count.
    """
    found: list[tuple[int, int, str]] = []
    line = count = before_line = 0
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.start[0] != line:
            line, before_line = token.start[0], count
        if token.type == tokenize.COMMENT and DIRECTIVE.match(token.string):
            found.append((before_line, count, token.string))
        docstring = token.type == tokenize.STRING and line in docstring_lines
        if token.type not in LAYOUT and not docstring:
            count += 1
    return found


def code_of(source: str) -> tuple[str, list[tuple[int, int, str]]]:
    """Return the code without its docstrings, and the comments that tools read."""
    tree = ast.parse(source)
    docstring_lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        ) and ast.get_docstring(node, clean=False):
            docstring = node.body.pop(0)
            end = docstring.end_lineno or docstring.lineno
            docstring_lines.update(range(docstring.lineno, end + 1))
    return ast.dump(tree), directives(source, docstring_lines)


def same_code(before: str, after: str) -> bool:
    """Whether two sources differ only in docstrings, comments or layout."""
    try:
        return code_of(before) == code_of(after)
    except (SyntaxError, UnicodeError, tokenize.TokenError):
        return False


def classify(base: str) -> tuple[bool, list[str], bool]:
    """Return `docs-only`, the changed test files and `adapters`."""
    # With rename detection on, a moved file lists only its new path.
    listing = git("diff", "--no-renames", "--name-status", "-z", base, "HEAD")
    fields = listing.split("\0")[:-1]
    documented = False
    tests: list[str] = []
    adapters = False
    for status, path in zip(fields[::2], fields[1::2], strict=True):
        if DOCS.fullmatch(path):
            documented |= not FRAGMENT.fullmatch(path)
            continue
        if TEST.fullmatch(path) and status in "AM":
            tests.append(path)
            adapters |= path.startswith(("tests/adapters/", "tests/conformance/"))
            adapters |= bool(ADAPTER_TEST.search(git("show", f"HEAD:{path}")))
            continue
        if (
            status == "M"
            and SOURCE.fullmatch(path)
            and not SHOWN.fullmatch(path)
            and same_code(git("show", f"{base}:{path}"), git("show", f"HEAD:{path}"))
        ):
            documented = True
            continue
        return False, [], False
    if not fields or (tests and not documented):
        return False, [], False
    return True, [t for t in tests if not t.startswith(ALWAYS_RUN)], adapters


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="the commit to compare with HEAD")
    docs_only, tests, adapters = classify(parser.parse_args().base)
    print(f"docs-only={str(docs_only).lower()}")
    print(f"tests={' '.join(tests)}")
    print(f"adapters={str(adapters).lower()}")


if __name__ == "__main__":
    main()
