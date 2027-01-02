"""The examples run in child interpreters, as in ``tests/dx/test_examples.py``.

The child interpreter holds each file's registrations and side effects, so
this test process sees none of them. Each file runs under its own
``run_name``, never ``"__main__"``. Its ``if __name__ == "__main__"`` demo block
therefore does not run. Each file runs in a fresh folder under the test's
temporary folder. A file that writes ``test.db`` or ``myapp.db`` then leaves
nothing in the repo. A file that blocks hits its time limit, and the failure
names the file.

Each marker group in ``MARKERS`` runs in its own child, under a test that
carries the marker. ``protean test`` skips the service markers with a
``--<service>`` option (``postgresql``, ``redis``, ``elasticsearch``,
``mysql``, ``mssql``, ``sqlite``). ``protean test -c FULL`` runs those markers.
The ``fastapi`` marker has no such option, so both commands run its group.

The include guard fails on a ``docs_src`` file that no documentation page
includes with ``--8<--``. A file that no page shows would otherwise stay in the
repo unnoticed.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from hooks.migration_guide import assemble
from tests.docs.support import (
    DOCS,
    DOCS_SRC,
    RELEASED_MIGRATION_FOLDERS,
    imported_package_files,
    module_name_for,
    package_dirs,
)
from tests.shared import (
    ELASTICSEARCH_URI,
    MSSQL_URI,
    MYSQL_URI,
    POSTGRES_URI,
    REDIS_URI,
)

pytestmark = pytest.mark.no_test_domain

# Example path (relative to docs_src) -> the pytest marker of the service or
# optional package it needs.
MARKERS: dict[str, str] = {
    "adapters/broker/redis-pubsub/001/domain.py": "redis",
    "adapters/broker/redis/001/domain.py": "redis",
    "adapters/cache/redis/001/domain.py": "redis",
    "adapters/database/elasticsearch/001/domain.py": "elasticsearch",
    "adapters/database/mssql/001/domain.py": "mssql",
    "adapters/database/mssql/002/domain.py": "mssql",
    "adapters/database/mysql/001/domain.py": "mysql",
    "adapters/database/mysql/002/domain.py": "mysql",
    "adapters/database/postgresql/001/domain.py": "postgresql",
    "adapters/database/postgresql/002/domain.py": "postgresql",
    "adapters/database/sqlite/001/domain.py": "sqlite",
    "reference/domain-elements/domain-constructor/008/domain.py": "postgresql",
    "guides/change-state/database-models/002/domain.py": "elasticsearch",
    "guides/change-state/database-models/003/domain.py": "elasticsearch",
    "guides/change-state/database-models/004/domain.py": "elasticsearch",
    "guides/change-state/temporal-queries/002/domain.py": "fastapi",
    "guides/fastapi/http-wide-events/001/domain.py": "fastapi",
    "guides/fastapi/http-wide-events/002/domain.py": "fastapi",
    "guides/fastapi/http-wide-events/003/domain.py": "fastapi",
    "guides/fastapi/index/001/domain.py": "fastapi",
    "guides/fastapi/index/002/domain.py": "fastapi",
    "guides/fastapi/index/003/domain.py": "fastapi",
    "guides/fastapi/index/004/domain.py": "fastapi",
    "guides/fastapi/index/005/domain.py": "fastapi",
    "guides/fastapi/index/006/domain.py": "fastapi",
    "guides/fastapi/index/007/domain.py": "fastapi",
    "guides/fastapi/index/008/app.py": "fastapi",
    "guides/fastapi/index/009/domain.py": "fastapi",
    "guides/fastapi/testing-endpoints/001/domain.py": "fastapi",
    "guides/fastapi/testing-endpoints/002/app.py": "fastapi",
    "guides/observability/correlation-and-causation/002/domain.py": "fastapi",
    "guides/getting-started/tutorial/bookshelf": "fastapi",
    "guides/getting-started/tutorial/tests/test_api.py": "fastapi",
    "guides/server/hardening/001/domain.py": "fastapi",
    "guides/server/monitoring/001/domain.py": "fastapi",
    "guides/server/opentelemetry/001/domain.py": "fastapi",
    "guides/server/opentelemetry/002/domain.py": "fastapi",
    "guides/server/opentelemetry/003/domain.py": "fastapi",
    "guides/server/production-deployment/001/domain.py": "fastapi",
    "patterns/application-service-vs-command-handler/001/domain.py": "fastapi",
    "patterns/application-service-vs-command-handler/002/domain.py": "fastapi",
    "patterns/application-service-vs-command-handler/003/domain.py": "fastapi",
    "reference/server/observability/001/domain.py": "fastapi",
    "reference/server/observability/002/domain.py": "fastapi",
    "reference/troubleshooting/003/domain.py": "fastapi",
}

# Marker -> environment variables its examples read to reach the service. The
# examples default to the service's standard port, and the test suite's Docker
# services listen on other ports (see tests/shared.py).
SERVICE_ENV: dict[str, dict[str, str]] = {
    "elasticsearch": {"ELASTICSEARCH_HOST": ELASTICSEARCH_URI["hosts"][0]},
    "mssql": {"MSSQL_URL": MSSQL_URI},
    "mysql": {"MYSQL_URL": MYSQL_URI},
    "postgresql": {"DATABASE_URL": POSTGRES_URI},
    # Database 7 keeps the examples' keys apart from the adapter tests' keys.
    "redis": {"REDIS_URL": f"{REDIS_URI}/7"},
}

# Example path (relative to docs_src) -> the exception it raises on purpose. The
# example passes only if it raises that exception.
EXPECTED_EXCEPTIONS: dict[str, str] = {
    # Points at a database that does not exist to show the error.
    "adapters/001/domain.py": "ConfigurationError",
    # Anti-patterns the page shows failing.
    "concepts/building-blocks/choosing-element-types/005/domain.py": "IncorrectUsageError",
    "concepts/building-blocks/choosing-element-types/006/domain.py": "IncorrectUsageError",
    "concepts/building-blocks/choosing-element-types/007/domain.py": "IncorrectUsageError",
}

# These are pytest-bdd step files. A step file's ``scenarios()`` call reads the
# config of the running pytest session. Outside pytest, that call raises
# IndexError at import time.
# Each file's behaviour test runs it under pytest with run_example_tests.
PYTEST_ONLY: frozenset[str] = frozenset(
    {
        "guides/testing/application-tests/bdd/ordering/test_place_order.py",
        "guides/testing/application-tests/bdd/registration/test_activate_user.py",
        "guides/testing/application-tests/bdd/registration/test_register_user.py",
        "guides/testing/integration-tests/integration/test_order_flow.py",
        "guides/testing/integration-tests/integration/test_persistence.py",
    }
)

# Seconds one example may run before the runner stops it and reports it.
EXAMPLE_TIMEOUT = 60


def discover_examples(root: Path) -> list[str]:
    """Return every example under ``root`` as a path relative to ``root``.

    A plain ``.py`` file is one example. A package is one example, named by its
    folder, and the files inside it are not listed on their own. An ``app.py``
    loads the ``domain.py`` of each subfolder beside it, so those ``domain.py``
    files are not listed on their own. The examples of the released migration
    guides are left out. Every other file is listed.
    """
    packages = set(package_dirs(root).values())
    loaded_by_apps = {
        sub / "domain.py"
        for app in root.rglob("app.py")
        for sub in app.parent.iterdir()
        if (sub / "domain.py").is_file()
    }

    def listed(path: Path) -> bool:
        return packages.isdisjoint(path.parents) and path not in loaded_by_apps

    files = [path for path in root.rglob("*.py") if listed(path)]
    examples = [path.relative_to(root).as_posix() for path in [*files, *packages]]
    return sorted(
        example
        for example in examples
        if not example.startswith(RELEASED_MIGRATION_FOLDERS)
    )


def _independent_example_count(root: Path) -> int:
    """Count the examples under ``root`` by walking the tree with ``os.walk``.

    This count does not call :func:`discover_examples`, so a broken glob in the
    discovery gives a different count. The folders of the released migration
    guides are left out.
    """
    total = 0
    loaded_by_apps = set()
    released = {
        os.path.join(root, *folder.split("/")[:-1])
        for folder in RELEASED_MIGRATION_FOLDERS
    }
    for folder, subfolders, filenames in os.walk(root):
        if folder in released:
            subfolders.clear()
            continue
        if "__init__.py" in filenames:
            # The package counts once, and nothing below it counts again.
            total += 1
            subfolders.clear()
            continue
        if "app.py" in filenames:
            # os.walk visits a folder before its subfolders, so the set holds
            # these paths before the walk reaches them.
            loaded_by_apps.update(
                os.path.join(folder, sub, "domain.py") for sub in subfolders
            )
        total += sum(
            1
            for name in filenames
            if name.endswith(".py") and os.path.join(folder, name) not in loaded_by_apps
        )
    return total


# The attribute names of the element decorators, such as ``aggregate`` in
# ``domain.aggregate`` placed on a class.
ELEMENT_DECORATORS = frozenset(
    {
        "aggregate",
        "entity",
        "value_object",
        "command",
        "event",
        "query",
        "projection",
        "process_manager",
        "command_handler",
        "event_handler",
        "query_handler",
        "projector",
        "domain_service",
        "application_service",
        "repository",
        "database_model",
        "subscriber",
        "upcaster",
    }
)


def element_decorators(root: Path) -> list[str]:
    """Return ``path:line`` for each element decorator on a class under ``root``.

    An element decorator is an attribute named after an element kind, called or
    not, such as ``domain.aggregate`` or ``domain.event(part_of=Order)`` placed
    on a class.
    The examples of the released migration guides are left out.
    """
    found = []
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        if relative.startswith(RELEASED_MIGRATION_FOLDERS):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        found.extend(f"{relative}:{line}" for line in _element_decorator_lines(tree))
    return found


def _element_decorator_lines(tree: ast.Module) -> list[int]:
    lines = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        for decorator in node.decorator_list:
            target = decorator.func if isinstance(decorator, ast.Call) else decorator
            if isinstance(target, ast.Attribute) and target.attr in ELEMENT_DECORATORS:
                lines.append(decorator.lineno)
    return lines


# The script the child interpreter runs.
RUNNER = Path(__file__).parent / "runners/docs_src_examples.py"
# Example files that the runner tests copy into a temporary docs_src folder.
RUNNER_CHECKS = Path(__file__).parent / "runner_checks"


def run_examples(
    root: Path,
    examples: list[str],
    expected: dict[str, str],
    workdir: Path,
    timeout: int = EXAMPLE_TIMEOUT,
    env: dict[str, str] | None = None,
) -> dict:
    """Run ``examples``, given relative to ``root``, in one child interpreter.

    ``env`` adds environment variables to the child's environment.

    Returns:
        The child's report, ``{"count": <examples run>, "failures": [...]}``.
        A failure line starts with the path of its example, relative to ``root``.
    """
    spec_path = workdir / "spec.json"
    report_path = workdir / "report.json"
    spec_path.write_text(
        json.dumps(
            {
                "root": str(root),
                "examples": examples,
                "expected": expected,
                "names": {example: module_name_for(example) for example in examples},
                "timeout": timeout,
                "workdir": str(workdir),
                "report": str(report_path),
            }
        )
    )
    try:
        result = subprocess.run(
            [sys.executable, str(RUNNER), str(spec_path)],
            capture_output=True,
            text=True,
            check=False,
            cwd=workdir,
            env={**os.environ, **(env or {})},
            # The per-example limit stops a slow example first. This limit stops
            # the whole run when the per-example limit fails to.
            timeout=timeout * len(examples) + 120,
        )
        returncode, stderr = result.returncode, result.stderr
    except subprocess.TimeoutExpired:
        returncode, stderr = None, "the run passed its overall time limit"
    assert report_path.is_file(), (
        f"the example runner crashed before writing its report "
        f"(exit {returncode}):\n{stderr}"
    )
    report = json.loads(report_path.read_text())
    assert "running" not in report, (
        f"the example runner stopped (exit {returncode}) while running "
        f"{report['running']}:\n{stderr}"
    )
    assert (returncode == 0) == (report["failures"] == []), stderr
    return report


EXAMPLES = discover_examples(DOCS_SRC)
GROUPS = [None, *sorted(set(MARKERS.values()))]


def _group_params() -> list:
    return [pytest.param(None, id="core")] + [
        pytest.param(marker, id=marker, marks=getattr(pytest.mark, marker))
        for marker in GROUPS[1:]
    ]


def test_example_discovery_is_not_vacuous():
    # An empty discovery would let the run below pass with no examples checked.
    # The count must match an independent walk, so a broken glob fails. The
    # count must also reach a minimum close to the real number of examples, so
    # deleting many examples at once fails the test.
    assert EXAMPLES, "discovered no examples under docs_src"
    assert len(EXAMPLES) == _independent_example_count(DOCS_SRC)
    assert len(EXAMPLES) >= 110
    assert "guides/getting-started/tutorial/bookshelf" in EXAMPLES


def test_only_the_released_migration_examples_are_left_out():
    migration = {
        example.split("/")[2]
        for example in EXAMPLES
        if example.startswith("reference/migration/")
    }
    assert "v0-19" in migration
    assert migration.isdisjoint({"v0-15", "v0-17", "v0-18"})


def test_discovery_leaves_out_a_released_folder_and_keeps_the_next_release(tmp_path):
    for folder in RELEASED_MIGRATION_FOLDERS:
        _write(tmp_path, folder + "001.py", "x = 1\n")
    _write(tmp_path, "reference/migration/v0-19/001/domain.py", "x = 1\n")

    assert discover_examples(tmp_path) == ["reference/migration/v0-19/001/domain.py"]
    assert _independent_example_count(tmp_path) == 1


def test_no_example_declares_an_element_with_a_decorator():
    assert element_decorators(DOCS_SRC) == []


def test_released_migration_examples_keep_their_decorators():
    # The check leaves these folders out, so they must hold decorators for the
    # exclusion to mean anything.
    released = DOCS_SRC / "reference/migration"
    assert any(
        _element_decorator_lines(ast.parse(path.read_text(encoding="utf-8")))
        for folder in RELEASED_MIGRATION_FOLDERS
        for path in (DOCS_SRC / folder).rglob("*.py")
    ), f"no decorator left under {released}"


def test_example_module_names_are_unique():
    # load_example registers each file under module_name_for(path). Two paths
    # that map to one name (``a-b.py`` and ``a_b.py``) would replace each other.
    paths = sorted(p.relative_to(DOCS_SRC).as_posix() for p in DOCS_SRC.rglob("*.py"))
    assert paths
    names: dict[str, list[str]] = {}
    for path in paths:
        names.setdefault(module_name_for(path), []).append(path)
    clashes = {name: group for name, group in names.items() if len(group) > 1}
    assert clashes == {}, f"docs_src paths that share a module name: {clashes}"


def test_tables_name_only_existing_examples():
    # A table entry for a deleted file would stay unnoticed. A new file with the
    # same name would then get that entry.
    stale = sorted(
        path
        for path in [*MARKERS, *EXPECTED_EXCEPTIONS, *PYTEST_ONLY]
        if path not in EXAMPLES
    )
    assert stale == [], f"table entries name no docs_src example: {stale}"


@pytest.mark.parametrize("marker", _group_params())
def test_every_example_runs_and_initializes(marker, tmp_path):
    examples = [
        path
        for path in EXAMPLES
        if MARKERS.get(path) == marker and path not in PYTEST_ONLY
    ]
    assert examples, f"no examples in the {marker or 'core'} group"

    report = run_examples(
        DOCS_SRC,
        examples,
        EXPECTED_EXCEPTIONS,
        tmp_path,
        env=SERVICE_ENV.get(marker),
    )

    assert report["count"] == len(examples)
    assert report["failures"] == [], (
        "docs_src examples failed to run and initialize:\n"
        + "\n".join(report["failures"])
    )


# `--8<-- "guides/x/001.py"`, `--8<-- "guides/x/001.py:section"` or
# `--8<-- "guides/x/001.py:10:20"`. The path is everything before the first colon.
# Snippets does not include `;--8<--`, which escapes the marker.
_INCLUDE = re.compile(r'(?<!;)--8<--\s+"([^":]+)[^"]*"')
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


def included_paths(docs: Path) -> set[str]:
    """Return every path a page under ``docs`` includes with ``--8<--``.

    An include inside an HTML comment does not count, because the page does
    not show it. Pages that ``mkdocs.yml`` excludes from the build still count.
    """
    included = set()
    for page in docs.rglob("*.md"):
        text = _HTML_COMMENT.sub("", assemble(page))
        included.update(_INCLUDE.findall(text))
    return included


def unincluded_files(root: Path, docs: Path) -> list[str]:
    """Return the ``.py`` files under ``root`` that no page under ``docs`` includes.

    A file counts as included when a page includes it directly. A module inside
    a package also counts when a directly included file imports that module,
    so a chapter that imports ``shop.models`` covers ``shop/models.py``.
    """
    files = sorted(path.relative_to(root).as_posix() for path in root.rglob("*.py"))
    included = {path for path in included_paths(docs) if path in files}
    packages = package_dirs(root)
    imported: set[str] = set()
    for path in included:
        tree = ast.parse((root / path).read_text(encoding="utf-8"))
        imported |= imported_package_files(tree, root, packages)
    return [path for path in files if path not in included | imported]


def test_every_docs_src_file_is_included_by_a_page():
    # A known include must appear, so a broken pattern cannot pass by matching
    # nothing.
    included = included_paths(DOCS)
    assert "guides/getting-started/hello/domain.py" in included

    missing = unincluded_files(DOCS_SRC, DOCS)
    assert missing == [], (
        "docs_src files that no page includes with --8<-- (include them in a "
        "page, or delete them):\n" + "\n".join(missing)
    )


def _write(root: Path, path: str, source: str) -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source)


def _copy(root: Path, name: str, path: str | None = None) -> None:
    """Copy ``runner_checks/<name>`` to ``path`` under ``root``, or to ``name``."""
    _write(root, path or name, (RUNNER_CHECKS / name).read_text(encoding="utf-8"))


_GOOD = (RUNNER_CHECKS / "good.py").read_text(encoding="utf-8")

_BROKEN = (RUNNER_CHECKS / "broken.py").read_text(encoding="utf-8")


def _broken(label: str) -> str:
    return _BROKEN.replace('"Broken"', f'"{label}"')


@pytest.fixture
def corpus(tmp_path):
    root = tmp_path / "docs_src"
    root.mkdir()
    workdir = tmp_path / "work"
    workdir.mkdir()
    return root, workdir


class TestRunner:
    def test_a_clean_example_passes(self, corpus):
        root, workdir = corpus
        _write(root, "good/domain.py", _GOOD)

        report = run_examples(root, ["good/domain.py"], {}, workdir)

        assert report == {"count": 1, "failures": []}

    def test_a_file_that_raises_on_import_names_the_file(self, corpus):
        root, workdir = corpus
        _write(root, "good/domain.py", _GOOD)
        _write(root, "guides/raises.py", "raise RuntimeError('boom')\n")

        report = run_examples(root, ["good/domain.py", "guides/raises.py"], {}, workdir)

        assert report["failures"] == ["guides/raises.py: RuntimeError: boom"]

    def test_a_file_that_declares_a_pydantic_validator_names_the_file(self, corpus):
        root, workdir = corpus
        _copy(root, "pydantic_validator.py")

        report = run_examples(root, ["pydantic_validator.py"], {}, workdir)

        assert len(report["failures"]) == 1
        assert report["failures"][0].startswith(
            "pydantic_validator.py: RemovedInProtean021Warning: "
        )
        assert "`lower_name` on `Account`" in report["failures"][0]

    def test_a_file_that_declares_a_pydantic_setting_names_the_file(self, corpus):
        root, workdir = corpus
        _copy(root, "pydantic_setting.py")

        report = run_examples(root, ["pydantic_setting.py"], {}, workdir)

        assert len(report["failures"]) == 1
        assert "`str_to_lower` on `Account`" in report["failures"][0]

    def test_every_broken_file_in_a_run_is_named(self, corpus):
        root, workdir = corpus
        _write(root, "first.py", "raise RuntimeError('one')\n")
        _write(root, "good/domain.py", _GOOD)
        _write(root, "second.py", "raise ValueError('two')\n")

        report = run_examples(
            root, ["first.py", "good/domain.py", "second.py"], {}, workdir
        )

        assert report == {
            "count": 3,
            "failures": ["first.py: RuntimeError: one", "second.py: ValueError: two"],
        }

    def test_a_file_that_kills_the_runner_names_itself(self, corpus):
        root, workdir = corpus
        _write(root, "good/domain.py", _GOOD)
        _copy(root, "exits.py")

        with pytest.raises(AssertionError, match="exit 3.*while running exits.py"):
            run_examples(root, ["good/domain.py", "exits.py"], {}, workdir)

    def test_a_domain_that_fails_init_names_the_file(self, corpus):
        root, workdir = corpus
        _write(root, "broken/domain.py", _broken("Broken"))

        report = run_examples(root, ["broken/domain.py"], {}, workdir)

        assert len(report["failures"]) == 1
        assert report["failures"][0].startswith("broken/domain.py: ")
        assert "Unresolved references" in report["failures"][0]

    def test_the_runner_leaves_an_uninitialized_domain_as_it_is(self, corpus):
        # The domain has an unresolved reference, so an init() after the
        # example would fail it.
        root, workdir = corpus
        _copy(root, "leaves_domain_uninitialized.py", "uninit/domain.py")

        report = run_examples(root, ["uninit/domain.py"], {}, workdir)

        assert report == {"count": 1, "failures": []}

    def test_a_broken_domain_an_app_loads_names_the_app(self, corpus):
        # The first domain is clean and only the second is broken, so the
        # failure shows the app ran past the first domain.
        root, workdir = corpus
        _copy(root, "app.py", "multi/app.py")
        _write(root, "multi/first/domain.py", _GOOD)
        _write(root, "multi/second/domain.py", _broken("Second"))

        report = run_examples(root, ["multi/app.py"], {}, workdir)

        assert len(report["failures"]) == 1
        assert report["failures"][0].startswith("multi/app.py: ")
        assert "Unresolved references" in report["failures"][0]

    def test_an_example_runs_once_and_is_in_sys_modules_while_it_runs(
        self, corpus, tmp_path
    ):
        # The example's init() traverses its folder. It would run the file a
        # second time if the runner had not put it in sys.modules first.
        root, workdir = corpus
        _copy(root, "counts_runs.py", "counted/domain.py")
        count = tmp_path / "count.txt"

        report = run_examples(
            root,
            ["counted/domain.py"],
            {},
            workdir,
            env={"RUN_COUNT_FILE": str(count)},
        )

        assert report == {"count": 1, "failures": []}
        assert count.read_text(encoding="utf-8") == "ran, in sys.modules: True\n"

    def test_each_example_closes_before_the_next_runs(self, corpus):
        # Both entries load one file, so the second builds a domain on the
        # folder the first one claimed. It passes only if the runner closed
        # the first domain.
        root, workdir = corpus
        _write(root, "good/domain.py", _GOOD)
        _copy(root, "again.py")

        report = run_examples(root, ["good/domain.py", "again.py"], {}, workdir)

        assert report == {"count": 2, "failures": []}

    def test_a_main_block_is_never_run(self, corpus):
        # If the runner used run_name "__main__", the block would sleep past
        # the one-second limit and the example would fail with a timeout.
        root, workdir = corpus
        source = _GOOD + (
            "\nif __name__ == '__main__':\n    import time\n    time.sleep(3600)\n"
        )
        _write(root, "demo/domain.py", source)

        report = run_examples(root, ["demo/domain.py"], {}, workdir, timeout=5)

        assert report == {"count": 1, "failures": []}

    def test_a_blocking_example_names_itself(self, corpus):
        root, workdir = corpus
        _copy(root, "blocks.py")

        report = run_examples(root, ["blocks.py"], {}, workdir, timeout=1)

        assert report["failures"] == [
            "blocks.py: ExampleTimeout: did not finish within 1 seconds"
        ]

    def test_an_expected_exception_that_is_raised_passes(self, corpus):
        root, workdir = corpus
        _copy(root, "shows_error.py")

        report = run_examples(
            root, ["shows_error.py"], {"shows_error.py": "ConfigurationError"}, workdir
        )

        assert report == {"count": 1, "failures": []}

    def test_an_expected_exception_that_is_not_raised_fails(self, corpus):
        root, workdir = corpus
        _write(root, "good/domain.py", _GOOD)

        report = run_examples(
            root, ["good/domain.py"], {"good/domain.py": "ConfigurationError"}, workdir
        )

        assert report["failures"] == [
            "good/domain.py: expected ConfigurationError, but it raised nothing"
        ]

    def test_a_different_exception_than_expected_fails(self, corpus):
        root, workdir = corpus
        _write(root, "wrong.py", "raise ValueError('not this one')\n")

        report = run_examples(
            root, ["wrong.py"], {"wrong.py": "ConfigurationError"}, workdir
        )

        assert report["failures"] == [
            (
                "wrong.py: expected ConfigurationError, but it raised "
                "ValueError: not this one"
            )
        ]

    def test_files_written_by_an_example_stay_out_of_the_root(self, corpus):
        root, workdir = corpus
        # The SQLite adapter tests write ``test.db`` into the working folder,
        # so this example writes a name no other test uses.
        written = "docs_src_runner_probe.db"
        _write(
            root,
            "writes/domain.py",
            _GOOD + f"\nopen({written!r}, 'w').write('x')\n",
        )

        report = run_examples(root, ["writes/domain.py"], {}, workdir)

        assert report == {"count": 1, "failures": []}
        assert not (root / written).exists()
        assert not (Path.cwd() / written).exists()
        # The file lands in the example's own folder under the test's folder,
        # which pytest removes, so nothing is left in the system temp folder.
        assert (workdir / "examples" / "0" / written).is_file()

    def test_a_package_runs_as_one_example(self, corpus):
        root, workdir = corpus
        _copy(root, "shop_package.py", "app/shop/__init__.py")
        _copy(root, "shop_handlers.py", "app/shop/handlers.py")

        assert discover_examples(root) == ["app/shop"]
        report = run_examples(root, ["app/shop"], {}, workdir)

        # The broken aggregate lives in a submodule, so this fails only if the
        # package's domain claims the package folder at init().
        assert len(report["failures"]) == 1
        assert report["failures"][0].startswith("app/shop: ")
        assert "Unresolved references" in report["failures"][0]


class TestDiscovery:
    def test_a_folder_with_an_app_is_one_example(self, tmp_path):
        _write(tmp_path, "page/001/app.py", "x = 1\n")
        _write(tmp_path, "page/001/shop/domain.py", "x = 1\n")
        _write(tmp_path, "page/001/billing/domain.py", "x = 1\n")
        _write(tmp_path, "page/002/domain.py", "x = 1\n")

        assert discover_examples(tmp_path) == [
            "page/001/app.py",
            "page/002/domain.py",
        ]
        assert _independent_example_count(tmp_path) == 2

    def test_an_app_absorbs_only_the_domain_files_of_its_subfolders(self, tmp_path):
        _write(tmp_path, "page/001/app.py", "x = 1\n")
        _write(tmp_path, "page/001/helpers.py", "x = 1\n")
        _write(tmp_path, "page/001/shop/domain.py", "x = 1\n")
        _write(tmp_path, "page/001/shop/models.py", "x = 1\n")
        _write(tmp_path, "page/001/shop/nested/domain.py", "x = 1\n")

        assert discover_examples(tmp_path) == [
            "page/001/app.py",
            "page/001/helpers.py",
            "page/001/shop/models.py",
            "page/001/shop/nested/domain.py",
        ]
        assert _independent_example_count(tmp_path) == 4

    def test_an_app_with_no_domain_subfolders_is_a_file_example(self, tmp_path):
        _write(tmp_path, "page/003/app.py", "x = 1\n")
        _write(tmp_path, "page/003/domain.py", "x = 1\n")

        assert discover_examples(tmp_path) == [
            "page/003/app.py",
            "page/003/domain.py",
        ]
        assert _independent_example_count(tmp_path) == 2

    def test_domain_files_with_no_app_are_examples_each(self, tmp_path):
        _write(tmp_path, "page/004/shop/domain.py", "x = 1\n")
        _write(tmp_path, "page/004/billing/domain.py", "x = 1\n")

        assert discover_examples(tmp_path) == [
            "page/004/billing/domain.py",
            "page/004/shop/domain.py",
        ]
        assert _independent_example_count(tmp_path) == 2


def _decorated(decorator: str) -> str:
    """Return an example that declares ``Order`` with ``domain.<decorator>``."""
    return (
        "from protean import Domain\n\n"
        "domain = Domain()\n\n\n"
        f"@domain.{decorator}\n"
        "class Order:\n"
        "    pass\n"
    )


class TestDecoratorCheck:
    _DECORATED = _decorated("aggregate")

    def test_a_decorated_class_is_named(self, tmp_path):
        _write(tmp_path, "guides/page/001/domain.py", self._DECORATED)

        assert element_decorators(tmp_path) == ["guides/page/001/domain.py:6"]

    def test_a_called_decorator_is_named(self, tmp_path):
        _write(
            tmp_path,
            "guides/page/001/domain.py",
            _decorated("event(part_of=X)"),
        )

        assert element_decorators(tmp_path) == ["guides/page/001/domain.py:6"]

    def test_the_unreleased_migration_guide_is_checked(self, tmp_path):
        _write(tmp_path, "reference/migration/v0-19/001/domain.py", self._DECORATED)

        assert element_decorators(tmp_path) == [
            "reference/migration/v0-19/001/domain.py:6"
        ]

    def test_the_released_migration_guides_are_left_out(self, tmp_path):
        for folder in RELEASED_MIGRATION_FOLDERS:
            _write(tmp_path, folder + "001.py", self._DECORATED)

        assert element_decorators(tmp_path) == []

    def test_a_class_statement_and_other_decorators_pass(self, tmp_path):
        _write(
            tmp_path,
            "guides/page/001/domain.py",
            "from dataclasses import dataclass\n"
            "from protean import Aggregate, Domain, invariant\n\n"
            "domain = Domain()\n\n\n"
            "@dataclass\n"
            "class Plain:\n"
            "    pass\n\n\n"
            "class Order(Aggregate):\n"
            "    @invariant.post\n"
            "    def check(self):\n"
            "        pass\n",
        )

        assert element_decorators(tmp_path) == []


class TestIncludeGuard:
    def test_a_file_no_page_includes_is_named(self, tmp_path):
        root, docs = tmp_path / "docs_src", tmp_path / "docs"
        _write(root, "guides/shown.py", "x = 1\n")
        _write(root, "guides/orphan.py", "x = 1\n")
        _write(docs, "page.md", '```python\n--8<-- "guides/shown.py"\n```\n')

        assert unincluded_files(root, docs) == ["guides/orphan.py"]

    def test_a_section_or_line_range_include_counts(self, tmp_path):
        root, docs = tmp_path / "docs_src", tmp_path / "docs"
        _write(root, "guides/a.py", "x = 1\n")
        _write(root, "guides/b.py", "x = 1\n")
        _write(
            docs,
            "page.md",
            '--8<-- "guides/a.py:full"\n\n--8<-- "guides/b.py:3:9"\n',
        )

        assert unincluded_files(root, docs) == []

    def test_package_modules_count_through_a_chapter_that_imports_them(self, tmp_path):
        root, docs = tmp_path / "docs_src", tmp_path / "docs"
        _write(root, "t/shop/__init__.py", "domain = None\n")
        _write(root, "t/shop/models.py", "x = 1\n")
        _write(root, "t/chapter.py", "from shop.models import x\n")
        _write(docs, "page.md", '--8<-- "t/chapter.py:full"\n')

        assert unincluded_files(root, docs) == []

    def test_package_modules_are_named_when_no_included_file_imports_them(
        self, tmp_path
    ):
        root, docs = tmp_path / "docs_src", tmp_path / "docs"
        _write(root, "t/shop/__init__.py", "domain = None\n")
        _write(root, "t/shop/models.py", "x = 1\n")
        _write(root, "t/chapter.py", "import os\n")
        _write(docs, "page.md", '--8<-- "t/chapter.py:full"\n')

        assert unincluded_files(root, docs) == [
            "t/shop/__init__.py",
            "t/shop/models.py",
        ]

    def test_an_include_in_an_html_comment_or_escaped_does_not_count(self, tmp_path):
        root, docs = tmp_path / "docs_src", tmp_path / "docs"
        _write(root, "guides/hidden.py", "x = 1\n")
        _write(root, "guides/escaped.py", "x = 1\n")
        _write(
            docs,
            "page.md",
            '<!--\n--8<-- "guides/hidden.py"\n-->\n\n;--8<-- "guides/escaped.py"\n',
        )

        assert unincluded_files(root, docs) == [
            "guides/escaped.py",
            "guides/hidden.py",
        ]

    def test_importing_only_the_package_does_not_cover_its_modules(self, tmp_path):
        root, docs = tmp_path / "docs_src", tmp_path / "docs"
        _write(root, "t/shop/__init__.py", "domain = None\n")
        _write(root, "t/shop/models.py", "x = 1\n")
        _write(root, "t/chapter.py", "import shop\n")
        _write(docs, "page.md", '--8<-- "t/chapter.py:full"\n')

        assert unincluded_files(root, docs) == ["t/shop/models.py"]
