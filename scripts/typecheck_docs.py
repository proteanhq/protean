#!/usr/bin/env python3
"""Run mypy and pyright with no Protean plugin over every docs example.

    uv run python scripts/typecheck_docs.py

The script checks the files in ``docs_src`` and the Python blocks of the pages
in ``docs`` that the page runner (``tests/support/snippets.py``) runs. It prints
each error with its file and line. It exits 1 when a checker reports an error,
and 2 when it cannot check every example.

A page becomes one or more modules. A new module starts at each block that
builds a ``Domain``, and at each block that declares a class, a function or a
``type`` statement whose name the current module already holds. A module starts
with the names the page runner gives a page, and imports the other names it uses
from the page's other modules. A ``# fragment`` block, a page on the page
runner's allowlist, the decision records and the generated API pages are
skipped.

An error in a page is reported at its page line. An error on a line that an
include brought in is reported at the line of its ``--8<--`` line. An error in a
migration guide with entry files is at a line of the built page, and the error
says so. ``hooks/migration_guide.py`` prints that page.

A line that shows an error on purpose carries the comment of each checker that
reports it: ``# type: ignore[<code>]`` for mypy, then
``# pyright: ignore[<rule>]``. A comment that no error needs is an error. The
script refuses an ignore comment with no code and a comment that sets a checker
for the whole file, because each can hide an error in other code.

The examples of the released migration guides are skipped, because they keep
the code of their release.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import symtable
import sys
import tempfile
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

REPO_ROOT = Path(__file__).resolve().parents[1]
# ``python scripts/typecheck_docs.py`` puts only ``scripts/`` on the path.
sys.path.insert(0, str(REPO_ROOT))

import protean
import protean.fields
from hooks.migration_guide import assemble
from tests.docs.support import RELEASED_MIGRATION_FOLDERS, package_dirs
from tests.docs.test_doc_pages_run import (
    ALLOWLIST,
    PYTHONPATH,
    SNIPPET_BASES,
    discover_pages,
)
from tests.support.snippets import (
    Block,
    SnippetError,
    builds_domain,
    include_expander,
    load_blocks,
)

MYPY_CONFIG = REPO_ROOT / "scripts" / "typecheck_docs_mypy.ini"
PYRIGHT_CONFIG = REPO_ROOT / "scripts" / "typecheck_docs_pyrightconfig.json"

# The import of each name the page runner puts in a page's namespace. A later
# entry wins, as it does in the runner.
PRELUDE = {
    **{name: f"from protean.fields import {name}" for name in protean.fields.__all__},
    **{name: f"from protean import {name}" for name in protean.__all__},
    "Any": "from typing import Any",
    "datetime": "import datetime",
    "decimal": "import decimal",
}
# The alias still holds when a block below imports ``Domain`` itself.
PRELUDE_DOMAIN = (
    "from protean import Domain as _Domain",
    'domain = _Domain(name="Page")',
)


class CheckError(RuntimeError):
    """The script cannot check the docs, so it must not report success."""


class Finding(NamedTuple):
    path: str
    line: int
    message: str


@dataclass
class PageModule:
    """One module built from consecutive blocks of a page."""

    page: Path
    name: str
    segment: int
    """The number of blocks up to this module that build a ``Domain``."""
    blocks: list[Block] = field(default_factory=list)
    bound: set[str] = field(default_factory=set)
    used: set[str] = field(default_factory=set)

    def add(self, block: Block, names: BlockNames) -> None:
        self.blocks.append(block)
        self.bound |= names.bound
        self.used |= names.used


class BlockNames(NamedTuple):
    bound: set[str]
    declared: set[str]
    """The names of the block's classes, functions and ``type`` statements."""
    used: set[str]


# ``# type: ignore`` or ``# pyright: ignore`` with no code, and a comment such as
# ``# mypy: ignore-errors`` or ``# pyright: basic`` that covers the whole file.
_BROAD_COMMENT = re.compile(
    r"#\s*(?:mypy:|(?:type|pyright):\s*ignore(?!\[[\w-])|pyright:(?!\s*ignore))"
)


def check_comments(path: Path, lines: Iterable[tuple[int, str]]) -> None:
    """Raise when a line of ``path`` holds a checker comment that names no error."""
    for number, line in lines:
        if _BROAD_COMMENT.search(line):
            raise CheckError(
                f"{path}:{number}: name the error the comment ignores, as in "
                f"`# type: ignore[arg-type]` or "
                f"`# pyright: ignore[reportArgumentType]`"
            )


def module_stem(path: str) -> str:
    """Return the module name for a path without its suffix."""
    return "m_" + re.sub(r"[^0-9A-Za-z_]", "_", path.replace("/", "__"))


def block_names(source: str) -> BlockNames:
    """Return the names ``source`` binds at module level, declares and uses."""
    tree = ast.parse(source)
    bound = {
        symbol.get_name()
        for symbol in symtable.symtable(source, "<block>", "exec").get_symbols()
        if symbol.is_assigned() or symbol.is_imported() or symbol.is_namespace()
    }
    declared = {
        node.name.id if isinstance(node, ast.TypeAlias) else node.name
        for node in tree.body
        if isinstance(
            node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef | ast.TypeAlias
        )
    }
    return BlockNames(bound, declared, set(_used_names(tree)))


def _used_names(tree: ast.AST) -> Iterator[str]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            yield node.id
        for annotation in _annotations(node):
            yield from _quoted_names(annotation)


def _annotations(node: ast.AST) -> Iterator[ast.expr]:
    """Yield the parts of ``node`` that a checker reads as types."""
    if isinstance(node, ast.AnnAssign | ast.arg) and node.annotation:
        yield node.annotation
    elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.returns:
        yield node.returns
    elif isinstance(node, ast.TypeAlias):
        yield node.value
    elif (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "cast"
        and node.args
    ):
        yield node.args[0]


def _quoted_names(annotation: ast.expr) -> Iterator[str]:
    """Yield the names inside the string constants of ``annotation``."""
    for node in ast.walk(annotation):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        try:
            quoted = ast.parse(node.value, mode="eval")
        except SyntaxError:
            # A string that is not a type, such as an item of ``Literal["a b"]``.
            continue
        yield from _used_names(quoted)


def split_page(page: Path, stem: str, blocks: Iterable[Block]) -> list[PageModule]:
    """Split the blocks of ``page`` that run into modules, in page order."""
    modules: list[PageModule] = []
    segment = 0
    for block in blocks:
        if block.fragment:
            continue
        try:
            names = block_names(block.source)
        except SyntaxError as exc:
            raise CheckError(f"{page}:{block.line}: {exc.msg}") from exc
        starts_segment = builds_domain(block.source)
        segment += starts_segment
        if not modules or starts_segment or names.declared & modules[-1].bound:
            module = PageModule(page, f"{stem}__{len(modules) + 1}", segment)
            if not modules and not starts_segment:
                module.bound.add("domain")
            modules.append(module)
        modules[-1].add(block, names)
    return modules


def check_coverage(
    page: Path, blocks: Iterable[Block], modules: Sequence[PageModule]
) -> None:
    """Raise unless each block of ``page`` that runs is in exactly one module."""
    placed = [block.line for module in modules for block in module.blocks]
    for block in blocks:
        count = placed.count(block.line)
        if not block.fragment and count != 1:
            raise CheckError(
                f"{page}:{block.line}: the block is in {count} modules, expected 1"
            )


def source_module(
    name: str, module: PageModule, modules: Sequence[PageModule]
) -> PageModule | None:
    """Return the other module of the page that ``module`` imports ``name`` from.

    A module of the same ``Domain`` comes first, then the prelude, which gives
    ``None``, then the latest earlier module, then the first later one.
    """
    index = modules.index(module)
    earlier = [m for m in reversed(modules[:index]) if name in m.bound]
    same_segment = [m for m in earlier if m.segment == module.segment]
    if same_segment:
        return same_segment[0]
    if name in PRELUDE:
        return None
    if name == "domain":
        # The page runner closes an earlier ``Domain`` and drops its name.
        earlier = []
    later = [m for m in modules[index + 1 :] if name in m.bound]
    return next(iter([*earlier, *later]), None)


def render(module: PageModule, modules: Sequence[PageModule]) -> tuple[str, list[int]]:
    """Return the source of ``module`` and the page line of each of its lines.

    The lines before the first block are at the first block's page line.
    """
    imported = {
        name: source
        for name in sorted(module.used - module.bound)
        if (source := source_module(name, module, modules))
    }
    lines = [
        statement
        for name, statement in PRELUDE.items()
        if name not in module.bound and name not in imported
    ]
    lines += [f"from {source.name} import {name}" for name, source in imported.items()]
    first = module is modules[0] and module.segment == 0
    if first and not any(
        "domain" in block_names(b.source).bound for b in module.blocks
    ):
        lines += PRELUDE_DOMAIN
    page_lines = [module.blocks[0].line] * len(lines)
    for block in module.blocks:
        for number, line in enumerate(block.source.splitlines(), start=1):
            if line.startswith("from __future__ import "):
                # Python accepts this import only at the top of a file.
                lines.insert(0, line)
                page_lines.insert(0, block.page_line(number))
            else:
                lines.append(line)
                page_lines.append(block.page_line(number))
    return "\n".join(lines) + "\n", page_lines


class Workspace:
    """The files the checkers read, and the docs location of each of their lines."""

    def __init__(self, folder: Path, docs_src: Path, docs: Path) -> None:
        self.docs_src = docs_src
        self.docs = docs
        # mypy gives each file one module name, so two examples named
        # ``001.py`` need copies under different names.
        self.copies = folder / "docs_src"
        self.pages = folder / "pages"
        self.copies.mkdir()
        self.pages.mkdir()
        try:
            self.packages = package_dirs(docs_src)
        except ValueError as exc:
            raise CheckError(str(exc)) from exc
        self.sources = [
            path
            for path in sorted(docs_src.rglob("*.py"))
            if not path.relative_to(docs_src)
            .as_posix()
            .startswith(RELEASED_MIGRATION_FOLDERS)
        ]
        self._origins: dict[Path, Path] = {}
        self._page_lines: dict[Path, tuple[Path, list[int]]] = {}
        self._names: dict[str, Path] = {}
        self._copy_sources()
        self._write_pages()

    def _copy_sources(self) -> None:
        for source in self.sources:
            text = source.read_text(encoding="utf-8")
            check_comments(source, enumerate(text.splitlines(), start=1))
            package = self._package_of(source)
            if package is None:
                relative = source.relative_to(self.docs_src).with_suffix("")
                name = self._claim(module_stem(relative.as_posix()), source)
                copy = self.copies / f"{name}.py"
            else:
                copy = self.copies / source.relative_to(package.parent)
                copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, copy)
            self._origins[copy] = source

    def _package_of(self, source: Path) -> Path | None:
        """Return the outermost package folder that holds ``source``."""
        folders = [f for f in self.packages.values() if source.is_relative_to(f)]
        return min(folders, key=lambda folder: len(folder.parts), default=None)

    def _claim(self, name: str, source: Path) -> str:
        if name in self._names:
            raise CheckError(f"{source} and {self._names[name]} share the name {name}")
        self._names[name] = source
        return name

    def _write_pages(self) -> None:
        bases = [_under(self.docs_src, base) for base in SNIPPET_BASES]
        expand = include_expander(bases)
        for page in discover_pages(self.docs):
            relative = page.relative_to(self.docs)
            if relative.as_posix() in ALLOWLIST:
                continue
            try:
                blocks = load_blocks(page, expand)
            except SnippetError as exc:
                raise CheckError(f"{page}: {exc}") from exc
            stem = module_stem(relative.with_suffix("").as_posix())
            modules = split_page(page, stem, blocks)
            check_coverage(page, blocks, modules)
            for module in modules:
                text, page_lines = render(module, modules)
                lines = zip(page_lines, text.splitlines(), strict=True)
                check_comments(page, lines)
                path = self.pages / f"{self._claim(module.name, page)}.py"
                path.write_text(text, encoding="utf-8")
                self._page_lines[path] = (page, page_lines)

    def page_modules(self) -> list[Path]:
        return list(self._page_lines)

    def copied_sources(self) -> list[Path]:
        return list(self._origins)

    def import_folders(self) -> list[Path]:
        """Return the folders a page or an example imports a package from."""
        pythonpath = [_under(self.docs_src, folder) for folder in PYTHONPATH]
        parents = {folder.parent for folder in self.packages.values()}
        return [*pythonpath, *sorted(parents - set(pythonpath))]

    def finding(self, path: Path, line: int, message: str) -> Finding:
        """Return a checker's error at the docs file and line it came from."""
        if path in self._page_lines:
            page, page_lines = self._page_lines[path]
            # pyright can report the end of a file, one line past the last.
            line = page_lines[min(line, len(page_lines)) - 1]
            if assemble(page) != page.read_text(encoding="utf-8"):
                message += " (a line of the built page)"
            return Finding(_display(page), line, message)
        return Finding(_display(self._origins.get(path, path)), line, message)


def _under(docs_src: Path, folder: Path) -> Path:
    """Return the page runner's ``folder`` for another ``docs_src``."""
    return Path(
        os.path.normpath(docs_src / os.path.relpath(folder, REPO_ROOT / "docs_src"))
    )


def _display(path: Path) -> str:
    return str(path.relative_to(REPO_ROOT) if path.is_relative_to(REPO_ROOT) else path)


_MYPY_ERROR = re.compile(r"^(?P<path>.+?):(?P<line>\d+): error: (?P<message>.*)$")
_MYPY_COUNT = re.compile(r"(?:checked|no issues found in) (\d+) source files?")


def run_mypy(workspace: Workspace, folder: Path) -> list[Finding]:
    files = [*workspace.copied_sources(), *workspace.page_modules()]
    search_path = [workspace.copies, workspace.pages, *workspace.import_folders()]
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "mypy",
            f"--config-file={MYPY_CONFIG}",
            f"--python-executable={sys.executable}",
            # A cache from an earlier run holds that run's temporary paths.
            f"--cache-dir={folder / 'mypy_cache'}",
            "--explicit-package-bases",
            "--show-absolute-path",
            "--hide-error-context",
            "--no-color-output",
            "--no-pretty",
            *map(str, files),
        ],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "MYPYPATH": os.pathsep.join(map(str, search_path))},
    )
    count = _MYPY_COUNT.search(result.stdout)
    if result.returncode > 1 or count is None:
        raise CheckError(f"mypy did not finish:\n{result.stdout}{result.stderr}")
    _check_count("mypy", int(count[1]), len(files))
    findings = []
    for line in result.stdout.splitlines():
        if match := _MYPY_ERROR.match(line):
            path, number = Path(match["path"]), int(match["line"])
            findings.append(workspace.finding(path, number, match["message"]))
    if result.returncode and not findings:
        raise CheckError(f"mypy failed with no error line:\n{result.stdout}")
    return findings


def run_pyright(workspace: Workspace, folder: Path) -> list[Finding]:
    executable = shutil.which("pyright")
    if executable is None:
        raise CheckError("pyright is not on PATH")
    config = folder / "pyrightconfig.json"
    # pyright ignores an absolute ``include`` path and then reads no file.
    include = [
        os.path.relpath(p, folder) for p in (workspace.docs_src, workspace.pages)
    ]
    exclude = [
        os.path.relpath(workspace.docs_src / released, folder)
        for released in RELEASED_MIGRATION_FOLDERS
    ]
    config.write_text(
        json.dumps(
            {
                "extends": str(PYRIGHT_CONFIG),
                "include": include,
                "exclude": ["**/__pycache__", *exclude],
                "extraPaths": [
                    str(path) for path in (workspace.pages, *workspace.import_folders())
                ],
            }
        ),
        encoding="utf-8",
    )
    result = subprocess.run(
        [
            executable,
            "--outputjson",
            "--project",
            str(config),
            "--pythonpath",
            sys.executable,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    report = parse_pyright_report(result.stdout)
    if report is None or result.returncode > 1:
        raise CheckError(f"pyright gave no report:\n{result.stdout}{result.stderr}")
    expected = len(workspace.sources) + len(workspace.page_modules())
    _check_count("pyright", report["summary"]["filesAnalyzed"], expected)
    findings = []
    for item in report["generalDiagnostics"]:
        if item["severity"] != "error":
            continue
        line = item.get("range", {}).get("start", {}).get("line", 0) + 1
        rule = f"  [{item['rule']}]" if "rule" in item else ""
        message = " ".join(item["message"].split())
        path = Path(item["file"])
        findings.append(workspace.finding(path, line, f"{message}{rule}"))
    return findings


def parse_pyright_report(stdout: str) -> dict | None:
    """Return the ``--outputjson`` report in ``stdout``, or ``None``.

    The node shim of the ``pyright`` package can print text before the report.
    """
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", stdout):
        try:
            candidate, _ = decoder.raw_decode(stdout, match.start())
        except json.JSONDecodeError:
            continue
        if isinstance(candidate, dict) and "generalDiagnostics" in candidate:
            return candidate
    return None


def _check_count(checker: str, read: int, given: int) -> None:
    if read < given:
        raise CheckError(f"{checker} read {read} of {given} files")


def report(checker: str, findings: Iterable[Finding]) -> int:
    """Print the findings of ``checker`` once each, and return how many there are."""
    unique = sorted(set(findings))
    print(f"{checker}: {len(unique)} errors")
    for finding in unique:
        print(f"{finding.path}:{finding.line}: {checker}: {finding.message}")
    return len(unique)


def check(docs_src: Path, docs: Path) -> int:
    """Run both checkers and return the number of errors."""
    for folder in (docs_src, docs):
        if not folder.is_dir():
            raise CheckError(f"{folder} is not a folder")
    # pyright resolves symbolic links, as in ``/tmp`` on macOS.
    with tempfile.TemporaryDirectory(prefix="typecheck-docs-") as scratch:
        folder = Path(scratch).resolve()
        workspace = Workspace(folder, docs_src.resolve(), docs.resolve())
        errors = report("mypy", run_mypy(workspace, folder))
        return errors + report("pyright", run_pyright(workspace, folder))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--docs-src", type=Path, default=REPO_ROOT / "docs_src")
    parser.add_argument("--docs", type=Path, default=REPO_ROOT / "docs")
    args = parser.parse_args(argv)
    try:
        return int(check(args.docs_src, args.docs) > 0)
    except CheckError as exc:
        print(f"typecheck_docs: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
