"""No test runs Python code that it keeps in a string.

Ruff and mypy never check code inside a string. A stale name in that code
fails only at run time, in the child process that runs it. The output of that
process is then the only error message. The
failure message says where to put the code instead.

The guard looks at every string constant under ``tests/`` that holds a newline
and parses as a Python module with a top-level ``import``, ``def`` or
``class``. It reports the string when a test writes it to a file, passes it to
``exec`` or hands it to ``python -c``. It follows a string through a name bound
to the string constant and through helper functions that write or run one of
their parameters.

The guard misses a code string that reaches a file or a run in any other way:

- through a loop variable or a container
- through an attribute, such as ``self.SOURCE``
- through a helper that a fixture returns
- through ``-c`` passed inside ``*args``
- through a name bound to another name, a function's return value or ``+``
  concatenation
- as a template whose placeholders stop ``ast.parse``
- as a string with no newline

``tests/conformance/test_plugin.py`` and ``tests/support/migrations.py`` run
code strings in these ways.

A code string that the guard finds fails it unless ``EXEMPT`` or
``EXEMPT_FILES`` covers it.
``EXEMPT`` holds strings that stay strings on purpose, each with its reason.

``EXEMPT_FILES`` exempts a whole file, with its reason. A file qualifies when a
static analyser only parses each code string the file writes, and the file never
imports or runs written code through ``importlib``, ``exec``, ``subprocess`` or
``sys.path``. Every code string in an exempt file passes the guard, including a
later string that does run code.
"""

from __future__ import annotations

import ast
import functools
import textwrap
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import NamedTuple

import pytest

HERE = Path(__file__).resolve().parent
TESTS = HERE.parent
REPO_ROOT = TESTS.parent

_COVERAGE_GUARD_INPUT = (
    "parse-only: the docs coverage guard reads it with ast to find which "
    "docs_src files a test or a docs_src conftest loads, and never runs it"
)
_INCLUDE_GUARD_INPUT = (
    "parse-only: the include guard reads it with ast to find which "
    "package modules a page includes, and never runs it"
)

_MANIFEST_INPUT = (
    "parse-only: reconcile_manifest reads the domain name from domain.py with "
    "ast, and never imports it"
)
_ADD_PLAN_INPUT = (
    "parse-only: plan_add_slice reads the name of the variable bound to "
    "Domain(...) from domain.py with ast, and never imports it"
)
_MYPY_INPUT = (
    "parse-only: mypy.api type-checks the module to exercise the plugin, and "
    "nothing imports or runs it"
)
_COMPUTED_FIELD_INPUT = (
    "parse-only: protean upgrade reads the source to find @computed_field "
    "methods, and never imports it"
)
_UPGRADE_INPUT = (
    "parse-only: protean upgrade reads the source to report or rewrite it, and "
    "nothing imports the result"
)

# A string stays a string only when a test parses it and never runs it, or when
# it is broken on purpose. Each EXEMPT reason starts with one of these.
_EXEMPT_REASONS = ("parse-only: ", "broken on purpose: ")

# Strings that stay strings on purpose, keyed ``path::key`` as _Module names
# them, with the reason.
EXEMPT: dict[str, str] = {
    "tests/cli/test_domain_loading.py::TestLocateDomain"
    ".test_import_error_inside_module_raises_no_domain_exception#1": (
        "broken on purpose: it imports a module that does not exist, so "
        "locate_domain raises NoDomainException"
    ),
    "tests/cli/test_upgrade.py::TestOpportunitiesCLI._old_project#1": (
        "broken on purpose: it imports removed field functions, so the domain "
        "does not load"
    ),
    "tests/docs/test_docs_src_is_tested.py::"
    "TestCoverageGuard.test_a_from_import_of_a_package_module_loads_it#1": _COVERAGE_GUARD_INPUT,
    "tests/docs/test_docs_src_is_tested.py::"
    "TestCoverageGuard.test_a_run_example_tests_call_loads_conftests_above_and_their_imports#1": _COVERAGE_GUARD_INPUT,
    "tests/docs/test_docs_src_is_tested.py::"
    "TestCoverageGuard.test_a_run_example_tests_call_loads_conftests_above_and_their_imports#2": _COVERAGE_GUARD_INPUT,
    "tests/docs/test_docs_src_is_tested.py::"
    "TestCoverageGuard.test_an_import_of_a_missing_subfolder_module_loads_only_the_package#1": _COVERAGE_GUARD_INPUT,
    "tests/docs/test_docs_src_is_tested.py::"
    "TestCoverageGuard.test_an_import_of_a_module_in_a_plain_subfolder_loads_it#1": _COVERAGE_GUARD_INPUT,
    "tests/docs/test_docs_src_is_tested.py::"
    "TestCoverageGuard.test_importing_only_the_package_does_not_load_its_modules#1": _COVERAGE_GUARD_INPUT,
    "tests/docs/test_docs_src_is_tested.py::"
    "TestCoverageGuard.test_load_example_calls_and_package_imports_count#1": _COVERAGE_GUARD_INPUT,
    "tests/docs/test_docs_src_runs.py::"
    "TestDecoratorCheck.test_a_class_statement_and_other_decorators_pass#1": (
        "parse-only: the decorator check reads it with ast to find element "
        "decorators, and never runs it"
    ),
    "tests/docs/test_docs_src_runs.py::"
    "TestIncludeGuard.test_importing_only_the_package_does_not_cover_its_modules#1": _INCLUDE_GUARD_INPUT,
    "tests/docs/test_docs_src_runs.py::"
    "TestIncludeGuard.test_package_modules_are_named_when_no_included_file_imports_them#1": _INCLUDE_GUARD_INPUT,
    "tests/docs/test_docs_src_runs.py::"
    "TestIncludeGuard.test_package_modules_count_through_a_chapter_that_imports_them#1": _INCLUDE_GUARD_INPUT,
    "tests/eval/test_ir_probe.py::"
    "test_build_ir_returns_empty_for_a_domain_that_will_not_import#1": (
        "broken on purpose: the domain raises on import, so build_ir returns {}"
    ),
    "tests/eval/test_ir_probe.py::test_build_ir_returns_empty_on_a_timeout#1": (
        "broken on purpose: the domain sleeps past the IR timeout, so build_ir "
        "returns {}"
    ),
    "tests/ext/test_mypy_plugin_strict.py::_CHILDREN_MODULE": _MYPY_INPUT,
    "tests/ext/test_mypy_plugin_strict.py::_PARENTS_MODULE": _MYPY_INPUT,
    "tests/scaffold/test_add_plan.py::_write_project#1": _ADD_PLAN_INPUT,
    "tests/scaffold/test_add_plan.py::"
    "test_resolves_annotated_and_attribute_form_domain_construction#1": _ADD_PLAN_INPUT,
    "tests/scaffold/test_add_plan.py::"
    "test_resolves_the_project_without_importing_domain_py#1": _ADD_PLAN_INPUT,
    "tests/scaffold/test_manifest.py::"
    "test_non_literal_domain_name_reads_as_drift_against_stored_literal#1": _MANIFEST_INPUT,
    "tests/scaffold/test_manifest.py::"
    "test_reconcile_derives_domain_name_from_annotated_assignment#1": _MANIFEST_INPUT,
    "tests/scaffold/test_manifest.py::"
    "test_reconcile_derives_domain_name_from_attribute_call#1": _MANIFEST_INPUT,
    "tests/scaffold/test_manifest.py::"
    "test_reconcile_ignores_domain_call_nested_in_a_function#1": _MANIFEST_INPUT,
    "tests/scaffold/test_manifest.py::"
    "test_reconcile_ignores_domain_call_on_computed_callable#1": _MANIFEST_INPUT,
    "tests/scaffold/test_manifest.py::"
    "test_reconcile_non_literal_domain_name_is_underivable#1": _MANIFEST_INPUT,
    "tests/scaffold/test_manifest.py::"
    "test_reconcile_prefers_module_level_domain_over_nested_one#1": _MANIFEST_INPUT,
    "tests/scaffold/test_manifest.py::"
    "test_reconcile_skips_calls_that_are_not_domain#1": _MANIFEST_INPUT,
    "tests/scaffold/test_manifest.py::"
    "test_reconcile_skips_domain_keyword_that_is_not_name#1": _MANIFEST_INPUT,
    "tests/scaffold/test_manifest.py::"
    "test_reconcile_takes_the_first_of_two_module_level_domains#1": _MANIFEST_INPUT,
    "tests/scaffold/test_slice_generator.py::"
    "test_default_fragment_reproduces_plan_add_slice#1": _ADD_PLAN_INPUT,
    "tests/scaffold/test_slice_identity.py::project#1": _ADD_PLAN_INPUT,
    "tests/scaffold/test_slice_identity.py::"
    "test_a_field_is_written_as_protean_upgrade_writes_it#2": (
        "parse-only: protean upgrade rewrites the source without importing it, "
        "and nothing runs it"
    ),
    "tests/test_provider_access_goes_through_helper.py::"
    "test_guard_reports_path_line_and_member:source": (
        "parse-only: find_violations reads it with ast to find provider access, "
        "and never runs it"
    ),
    "tests/upgrade/test_association_pass.py::"
    "TestValueObjects.test_a_field_star_import_alone_is_listed:text": _UPGRADE_INPUT,
    "tests/upgrade/test_association_pass.py::"
    "TestValueObjects.test_a_read_that_the_rewrite_of_a_field_copies_is_listed:imports": _UPGRADE_INPUT,
    "tests/upgrade/test_association_pass.py::"
    "TestValueObjects.test_a_value_object_list_is_listed_as_left:imports": _UPGRADE_INPUT,
    "tests/upgrade/test_association_pass.py::"
    "TestValueObjects.test_the_base_named_without_a_call_is_not_listed:text": _UPGRADE_INPUT,
    "tests/upgrade/test_codemod_child_methods.py::"
    "TestReceivers.test_a_list_that_only_an_extending_class_has_is_reported:end": _UPGRADE_INPUT,
    "tests/upgrade/test_codemod_child_methods.py::"
    "TestRemove.test_one_child_in_an_open_block_is_removed:code": _UPGRADE_INPUT,
    "tests/upgrade/test_codemod_value_object_from_entity.py::"
    "TestClassForms.test_a_class_of_another_domain_is_reported:end": _UPGRADE_INPUT,
    "tests/upgrade/test_codemod_value_object_from_entity.py::"
    "TestClassForms.test_a_domain_that_a_function_binds_is_reported:end": _UPGRADE_INPUT,
    "tests/upgrade/test_codemod_value_object_from_entity.py::"
    "TestClassForms.test_a_fixture_that_may_give_another_domain_is_reported:end": _UPGRADE_INPUT,
    "tests/upgrade/test_codemod_value_object_from_entity.py::"
    "TestClassForms.test_two_spellings_of_one_domain_share_the_class:end": _UPGRADE_INPUT,
    "tests/upgrade/test_codemod_value_object_from_entity.py::"
    "TestFields.test_a_second_site_reports_the_nested_class_too:end": _UPGRADE_INPUT,
    "tests/upgrade/test_codemod_value_object_from_entity.py::"
    "TestFields.test_entities_that_hold_each_other_are_reported:end": _UPGRADE_INPUT,
    "tests/upgrade/test_codemod_value_object_from_entity.py::"
    "TestFields.test_methods_and_plain_names_of_the_entity_are_left_out#1": _UPGRADE_INPUT,
    "tests/upgrade/test_codemod_value_object_from_entity.py::"
    "TestNames.test_an_existing_class_of_that_name_is_reported#1": _UPGRADE_INPUT,
    "tests/upgrade/test_computed_field_pass.py::ELEMENTS": _COMPUTED_FIELD_INPUT,
    "tests/upgrade/test_computed_field_pass.py::"
    "test_a_method_named_computed_field_from_another_module_is_silent#1": _COMPUTED_FIELD_INPUT,
    "tests/upgrade/test_database_adapter.py::DOMAIN": (
        "parse-only: load_project reads the Domain(...) call from domain.py with "
        "ast, and never imports it"
    ),
}

# Files whose code strings stay strings, keyed by path, with the reason.
EXEMPT_FILES: dict[str, str] = {
    "tests/config/test_default_config_keys.py": (
        "Writes source to a file only so the default-config-key scan parses it, "
        "and never imports or runs it."
    ),
    "tests/dx/test_foundation_skill_fields.py": (
        "Writes source to a file only so the money and link checks parse it, "
        "and never imports or runs it."
    ),
    "tests/dx/test_pack_message_limits.py": (
        "Writes source to a file only so the limit check parses it, "
        "and never imports or runs it."
    ),
    "tests/dx/test_pack_field_form.py": (
        "Writes source to a file only so protean upgrade parses it, "
        "and never imports or runs it."
    ),
    "tests/ir/analysis/test_dataflow.py": (
        "Writes source to a file only so the dataflow analyser parses it, "
        "and never imports or runs it."
    ),
    "tests/ir/analysis/test_element_index.py": (
        "Writes source to a file only so the element index parses it, "
        "and never imports or runs it."
    ),
    "tests/ir/analysis/test_facts.py": (
        "Writes source to a file only so fact extraction parses it, "
        "and never imports or runs it."
    ),
    "tests/ir/analysis/test_symbols.py": (
        "Writes source to a file only so the symbol table parses it, "
        "and never imports or runs it."
    ),
    "tests/upgrade/test_abstract_registration.py": (
        "Writes source to a file only so protean upgrade parses it, "
        "and never imports or runs it."
    ),
    "tests/upgrade/test_identifier_length.py": (
        "Writes source to a file only so protean upgrade parses it, "
        "and never imports or runs it."
    ),
    "tests/upgrade/test_leftover_imports.py": (
        "Writes source to a file only so protean upgrade parses it, "
        "and never imports or runs it."
    ),
    "tests/upgrade/test_report_rules.py": (
        "Writes source to a file only so protean upgrade parses it, "
        "and never imports or runs it."
    ),
}

SINK_METHODS = frozenset({"write_text", "write", "writelines"})
SINK_FUNCTIONS = frozenset({"exec"})
DEFINITIONS = (
    ast.Import,
    ast.ImportFrom,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
)

pytestmark = pytest.mark.no_test_domain


def _is_code(text: str) -> bool:
    """Return whether ``text`` is a multi-line module with a top-level definition."""
    if "\n" not in text:
        return False
    try:
        module = ast.parse(textwrap.dedent(text))
    except SyntaxError:
        return False
    return any(isinstance(node, DEFINITIONS) for node in module.body)


def _literal_text(node: ast.expr) -> str | None:
    """Return the text of a string literal or f-string, with each field as ``x``."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            part.value if isinstance(part, ast.Constant) else "x"
            for part in node.values
        )
    return None


def _call_name(call: ast.Call) -> str:
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    if isinstance(call.func, ast.Name):
        return call.func.id
    return ""


_Position = tuple[int, int]


def _position(node: ast.stmt | ast.expr) -> _Position:
    return node.lineno, node.col_offset


class _Module:
    """The code strings in one test file, and the places that run them.

    A string bound to a name has the key ``NAME``, or ``scope:NAME`` inside a
    function or class. A later code string bound to the same name in the same
    scope adds ``@K``, where K counts those bindings in source order. A string
    written inline has the key ``scope#N``, where N counts the inline code
    strings of that scope in source order.
    """

    def __init__(self, rel: str, source: str) -> None:
        self.rel = rel
        self.tree = ast.parse(source)
        self.scopes: dict[ast.AST, str] = {}
        self.code_names: dict[tuple[str, str], list[tuple[_Position, str]]] = {}
        self.inline: dict[ast.AST, str] = {}
        self.methods: set[ast.AST] = set()
        self._inline_counts: dict[str, int] = {}
        self._index(self.tree, "")

    def _index(self, node: ast.AST, scope: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                self._enter(node, child, scope)
                continue
            self.scopes.setdefault(child, scope)
            if isinstance(child, ast.Assign | ast.AnnAssign) and self._names_code(
                child, scope
            ):
                self._index_targets(child, scope)
                continue
            if isinstance(child, ast.expr) and _code_text(child) is not None:
                count = self._inline_counts.get(scope, 0) + 1
                self._inline_counts[scope] = count
                self.inline[child] = f"{scope or '<module>'}#{count}"
                continue
            self._index(child, scope)

    def _enter(
        self,
        parent: ast.AST,
        child: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef,
        scope: str,
    ) -> None:
        inner = f"{scope}.{child.name}" if scope else child.name
        self.scopes[child] = inner
        if isinstance(parent, ast.ClassDef) and _binds_receiver(child):
            self.methods.add(child)
        self._index(child, inner)

    def _names_code(self, node: ast.Assign | ast.AnnAssign, scope: str) -> bool:
        """Remember each name that ``node`` binds to a code string."""
        if node.value is None or _code_text(node.value) is None:
            return False
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if isinstance(target, ast.Name):
                bindings = self.code_names.setdefault((scope, target.id), [])
                key = f"{scope}:{target.id}" if scope else target.id
                if bindings:
                    key = f"{key}@{len(bindings) + 1}"
                bindings.append((_position(node), key))
        return True

    def _index_targets(self, node: ast.Assign | ast.AnnAssign, scope: str) -> None:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            self.scopes.setdefault(target, scope)
            self._index(target, scope)

    def code_in(self, node: ast.expr, scope: str) -> Iterator[str]:
        """Yield the key of each code string that ``node`` reads."""
        for sub in ast.walk(node):
            if sub in self.inline:
                yield self.inline[sub]
            elif isinstance(sub, ast.Name):
                yield from self._named(sub, scope)

    def _named(self, use: ast.Name, scope: str) -> list[str]:
        """Return the keys of the code strings that ``use`` can read.

        In its own scope a name reads the bindings before it, or every binding
        when none comes before, as in a loop. From an enclosing scope it reads
        every binding.
        """
        for owner in _enclosing(scope):
            bindings = self.code_names.get((owner, use.id))
            if not bindings:
                continue
            keys = [key for _, key in bindings]
            if owner != scope:
                return keys
            before = [key for at, key in bindings if at < _position(use)]
            return before or keys
        return []

    def functions(
        self,
    ) -> Iterator[tuple[ast.FunctionDef | ast.AsyncFunctionDef, bool]]:
        """Yield each function, and whether a call binds its first parameter."""
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                yield node, node in self.methods

    def calls(self) -> Iterator[tuple[ast.Call, str]]:
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call):
                yield node, self.scopes.get(node, "")


def _code_text(node: ast.expr) -> str | None:
    """Return the code text ``node`` builds, or None when it builds no code."""
    if isinstance(node, ast.Call) and _call_name(node) == "dedent" and node.args:
        node = node.args[0]
    text = _literal_text(node)
    return text if text is not None and _is_code(text) else None


def _binds_receiver(
    func: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef,
) -> bool:
    """Return whether a call through an instance or class fills the first parameter."""
    if isinstance(func, ast.ClassDef):
        return False
    return not any(
        isinstance(d, ast.Name) and d.id == "staticmethod" for d in func.decorator_list
    )


def _enclosing(scope: str) -> Iterator[str]:
    """Yield ``scope`` and each scope around it, out to the module."""
    parts = scope.split(".") if scope else []
    for end in range(len(parts), -1, -1):
        yield ".".join(parts[:end])


# A helper's positional parameters as a caller fills them, and the names of the
# parameters it writes or runs.
_Sink = tuple[tuple[str, ...], frozenset[str]]


def _run_args(call: ast.Call, sinks: dict[str, set[_Sink]]) -> list[ast.expr]:
    """Return the arguments of ``call`` that it writes to a file or runs."""
    name = _call_name(call)
    if name in SINK_METHODS or name in SINK_FUNCTIONS:
        return [*call.args, *(kw.value for kw in call.keywords)]
    program = _python_c_args(call)
    if program:
        return program
    return [arg for sink in sinks.get(name, ()) for arg in _bound_args(call, sink)]


def _bound_args(call: ast.Call, sink: _Sink) -> list[ast.expr]:
    """Return the arguments of ``call`` that fill the parameters ``sink`` names."""
    positional, names = sink
    by_position = [
        arg for param, arg in zip(positional, call.args, strict=False) if param in names
    ]
    by_keyword = [kw.value for kw in call.keywords if kw.arg in names]
    return by_position + by_keyword


def _python_c_args(call: ast.Call) -> list[ast.expr]:
    """Return the items after ``-c`` in a command list that ``call`` receives."""
    for arg in [*call.args, *(kw.value for kw in call.keywords)]:
        if not isinstance(arg, ast.List | ast.Tuple):
            continue
        for index, item in enumerate(arg.elts):
            if isinstance(item, ast.Constant) and item.value == "-c":
                return list(arg.elts[index + 1 :])
    return []


class _Helper(NamedTuple):
    """A function with parameters, and the calls in its body."""

    func: ast.FunctionDef | ast.AsyncFunctionDef
    positional: tuple[str, ...]
    params: frozenset[str]
    calls: list[ast.Call]


def _helpers(modules: list[_Module]) -> Iterator[_Helper]:
    for module in modules:
        for func, is_method in module.functions():
            arguments = func.args
            params = frozenset(
                a.arg
                for a in [
                    *arguments.posonlyargs,
                    *arguments.args,
                    *arguments.kwonlyargs,
                ]
            )
            if params:
                calls = [node for node in ast.walk(func) if isinstance(node, ast.Call)]
                yield _Helper(func, _positional(func, is_method), params, calls)


def _helper_sinks(modules: list[_Module]) -> dict[str, set[_Sink]]:
    """Map each helper name to the parameters it writes or runs, followed to a fixed point."""
    helpers = list(_helpers(modules))
    found: dict[ast.AST, tuple[str, _Sink]] = {}
    changed = True
    while changed:
        changed = False
        sinks = _by_name(found)
        for helper in helpers:
            func = helper.func
            names = _params_run_by(helper, sinks)
            if names and (func not in found or found[func][1][1] != names):
                found[func] = (func.name, (helper.positional, names))
                changed = True
    return _by_name(found)


def _by_name(found: dict[ast.AST, tuple[str, _Sink]]) -> dict[str, set[_Sink]]:
    sinks: dict[str, set[_Sink]] = {}
    for name, sink in found.values():
        sinks.setdefault(name, set()).add(sink)
    return sinks


def _positional(
    func: ast.FunctionDef | ast.AsyncFunctionDef, is_method: bool
) -> tuple[str, ...]:
    params = [a.arg for a in [*func.args.posonlyargs, *func.args.args]]
    return tuple(params[1:] if is_method else params)


def _params_run_by(helper: _Helper, sinks: dict[str, set[_Sink]]) -> frozenset[str]:
    """Return the names of the parameters that ``helper`` writes or runs."""
    return frozenset(
        sub.id
        for call in helper.calls
        for arg in _run_args(call, sinks)
        for sub in ast.walk(arg)
        if isinstance(sub, ast.Name) and sub.id in helper.params
    )


def _scan(sources: dict[str, str]) -> frozenset[str]:
    """Return ``path::key`` for every code string in ``sources`` that a test runs."""
    modules = [_Module(rel, source) for rel, source in sources.items()]
    sinks = _helper_sinks(modules)
    found: set[str] = set()
    for module in modules:
        for call, scope in module.calls():
            for arg in _run_args(call, sinks):
                for key in module.code_in(arg, scope):
                    found.add(f"{module.rel}::{key}")
    return frozenset(found)


@functools.cache
def _run_code_strings() -> frozenset[str]:
    """Return ``path::key`` for every code string under ``tests/`` that a test runs."""
    return _scan(
        {
            path.relative_to(REPO_ROOT).as_posix(): path.read_text()
            for path in sorted(TESTS.rglob("*.py"))
        }
    )


def _path(key: str) -> str:
    return key.split("::", 1)[0]


def _unlisted(
    found: frozenset[str],
    exempt: Mapping[str, str],
    exempt_files: Mapping[str, str],
) -> list[str]:
    """Return the sorted keys in ``found`` that no exemption covers."""
    return sorted(
        key for key in found - exempt.keys() if _path(key) not in exempt_files
    )


def _stale_file_exemptions(
    found: frozenset[str], exempt_files: Mapping[str, str]
) -> list[str]:
    """Return the sorted paths in ``exempt_files`` that hold no key in ``found``."""
    paths = {_path(key) for key in found}
    return sorted(path for path in exempt_files if path not in paths)


def _covered_twice(
    exempt: Mapping[str, str], exempt_files: Mapping[str, str]
) -> list[str]:
    """Return the sorted EXEMPT keys whose file is exempt."""
    return sorted(key for key in exempt if _path(key) in exempt_files)


WHERE_CODE_GOES = """
Write the code as a .py file instead:
  - A module the child imports goes next to the test.
  - Tests or a project that a child pytest session runs go in a project_checks/
    or asset_checks/ folder next to the test, copied in with run_tests_in from
    tests/support/project_tests.py.
  - An example under docs_src/ runs through run_example_tests from
    tests/docs/support.py.
A string that must stay a string goes into EXEMPT, or into EXEMPT_FILES when
the whole file only parses the code it writes, each with its reason."""


def _check_no_new(
    found: frozenset[str],
    exempt: Mapping[str, str],
    exempt_files: Mapping[str, str],
) -> None:
    new = _unlisted(found, exempt, exempt_files)
    assert not new, (
        "These tests run Python code kept in a string, which ruff and mypy never "
        "check:\n  " + "\n  ".join(new) + WHERE_CODE_GOES
    )


def _check_file_exemptions(
    found: frozenset[str], exempt_files: Mapping[str, str]
) -> None:
    stale = _stale_file_exemptions(found, exempt_files)
    assert not stale, (
        "Remove these file exemptions, whose file has no code string that a "
        f"test writes or runs: {stale}"
    )


def _check_not_covered_twice(
    exempt: Mapping[str, str], exempt_files: Mapping[str, str]
) -> None:
    twice = _covered_twice(exempt, exempt_files)
    assert not twice, (
        "Remove these EXEMPT keys, whose file is in EXEMPT_FILES:\n  "
        + "\n  ".join(twice)
    )


def test_no_new_test_runs_code_from_a_string() -> None:
    _check_no_new(_run_code_strings(), EXEMPT, EXEMPT_FILES)


def test_every_exemption_matches_a_code_string() -> None:
    stale = sorted(EXEMPT.keys() - _run_code_strings())
    assert not stale, f"Remove these EXEMPT entries, which match nothing: {stale}"


@pytest.mark.parametrize("key", sorted(EXEMPT))
def test_every_exemption_gives_an_allowed_reason(key: str) -> None:
    assert EXEMPT[key].startswith(_EXEMPT_REASONS), (
        f"The reason for {key} must start with one of {_EXEMPT_REASONS}: "
        f"{EXEMPT[key]!r}"
    )


def test_every_file_exemption_matches_a_code_string() -> None:
    _check_file_exemptions(_run_code_strings(), EXEMPT_FILES)


def test_no_exemption_names_a_string_in_an_exempt_file() -> None:
    _check_not_covered_twice(EXEMPT, EXEMPT_FILES)


HELPER_BY_KEYWORD = '''
SRC = """
import os
"""


def write_module(path, *, body):
    path.write_text(body)


def test_it(tmp_path):
    write_module(tmp_path / "m.py", body=SRC)
'''

HELPER_ON_A_METHOD = '''
SRC = """
import os
"""


class TestIt:
    def _write(self, tmp_path, body):
        (tmp_path / "m.py").write_text(body)

    def test_it(self, tmp_path):
        self._write(tmp_path, SRC)
'''

TWO_INLINE_STRINGS = '''
def test_it(tmp_path):
    (tmp_path / "a.py").write_text("""
import os
""")
    (tmp_path / "b.py").write_text("""
import sys
""")
'''

PARSED_ONLY = '''
import ast

SRC = """
import os
"""


def test_it():
    assert ast.parse(SRC)
'''

SINKS = '''
import subprocess
import sys

SRC = """
import os
"""


def test_exec():
    exec(SRC)


def test_python_c():
    subprocess.run([sys.executable, "-c", """
import os
"""])


def test_python_c_by_keyword():
    subprocess.run(args=[sys.executable, "-c", """
import os
"""])
'''

REASSIGNED = '''
def test_it():
    source = """
import os
"""
    exec(source)
    source = """
import sys
"""
    exec(source)
'''

REBOUND_AFTER_USE = '''
import ast


def test_it():
    src = """
import os
"""
    exec(src)
    src = """
import sys
"""
    ast.parse(src)
'''


def test_a_keyword_argument_to_a_helper_is_followed() -> None:
    assert _scan({"t.py": HELPER_BY_KEYWORD}) == {"t.py::SRC"}


def test_a_method_helper_skips_its_receiver() -> None:
    assert _scan({"t.py": HELPER_ON_A_METHOD}) == {"t.py::SRC"}


def test_each_inline_string_in_a_scope_has_its_own_key() -> None:
    assert _scan({"t.py": TWO_INLINE_STRINGS}) == {"t.py::test_it#1", "t.py::test_it#2"}


def test_a_string_that_is_only_parsed_is_not_reported() -> None:
    assert _scan({"t.py": PARSED_ONLY}) == frozenset()


def test_exec_and_python_c_are_reported() -> None:
    assert _scan({"t.py": SINKS}) == {
        "t.py::SRC",
        "t.py::test_python_c#1",
        "t.py::test_python_c_by_keyword#1",
    }


def test_each_binding_of_a_reassigned_name_has_its_own_key() -> None:
    assert _scan({"t.py": REASSIGNED}) == {
        "t.py::test_it:source",
        "t.py::test_it:source@2",
    }


def test_a_use_reads_only_the_bindings_before_it() -> None:
    assert _scan({"t.py": REBOUND_AFTER_USE}) == {"t.py::test_it:src"}


def test_an_exempt_file_hides_its_code_strings() -> None:
    found = _scan({"t.py": SINKS})
    assert _unlisted(found, {}, {"t.py": "reason"}) == []


@pytest.mark.parametrize("exempt_path", ["t.py.bak", "t", "t.p"])
def test_a_file_exemption_covers_only_its_own_path(exempt_path: str) -> None:
    found = _scan({"t.py": SINKS})
    assert _unlisted(found, {}, {exempt_path: "reason"}) == [
        "t.py::SRC",
        "t.py::test_python_c#1",
        "t.py::test_python_c_by_keyword#1",
    ]


def test_an_exempt_string_is_not_new() -> None:
    found = _scan({"t.py": SINKS, "u.py": SINKS})
    exempt = {"t.py::SRC": "reason", "t.py::test_python_c#1": "reason"}
    assert _unlisted(found, exempt, {"u.py": "reason"}) == [
        "t.py::test_python_c_by_keyword#1"
    ]


def test_a_new_string_fails_the_guard_and_says_where_code_goes() -> None:
    found = _scan({"t.py": SINKS})
    with pytest.raises(AssertionError) as failure:
        _check_no_new(found, {}, {})
    message = " ".join(str(failure.value).split())
    assert "t.py::test_python_c#1" in message
    assert (
        "into EXEMPT, or into EXEMPT_FILES when the whole file only parses the "
        "code it writes, each with its reason." in message
    )


def test_a_file_exemption_with_no_code_string_is_stale() -> None:
    found = _scan({"t.py": PARSED_ONLY})
    assert _stale_file_exemptions(found, {"t.py": "reason"}) == ["t.py"]


def test_a_stale_file_exemption_fails_the_guard_and_names_the_file() -> None:
    found = _scan({"t.py": PARSED_ONLY})
    with pytest.raises(AssertionError, match=r"writes or runs: \['t\.py'\]"):
        _check_file_exemptions(found, {"t.py": "reason"})


def test_a_file_exemption_with_a_code_string_passes_the_guard() -> None:
    _check_file_exemptions(_scan({"t.py": SINKS}), {"t.py": "reason"})


def test_an_exemption_in_an_exempt_file_fails_the_guard() -> None:
    exempt = {
        "t.py::SRC": "reason",
        "t.py::test_exec#1": "reason",
        "u.py::SRC": "reason",
    }
    assert _covered_twice(exempt, {"t.py": "reason"}) == [
        "t.py::SRC",
        "t.py::test_exec#1",
    ]
    with pytest.raises(AssertionError, match="t.py::SRC"):
        _check_not_covered_twice(exempt, {"t.py": "reason"})


def test_an_exemption_outside_exempt_files_passes_the_guard() -> None:
    _check_not_covered_twice({"u.py::SRC": "reason"}, {"t.py": "reason"})


def test_a_file_exemption_with_a_code_string_is_not_stale() -> None:
    found = _scan({"t.py": SINKS})
    assert _stale_file_exemptions(found, {"t.py": "reason"}) == []
