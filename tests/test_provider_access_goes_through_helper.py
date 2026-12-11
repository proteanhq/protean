"""Check that tests read database adapter members only through ``provider_adapter``.

``domain.databases[name]`` is changing from the adapter itself to a provider
service that holds the adapter. The service has a short list of members. A test
that reads or assigns another member (``_engine``, ``_metadata``, ``dao_for`` and
the like) gets the adapter from ``tests.shared.provider_adapter``. When the
container changes, a maintainer edits only that helper.

A line-based grep cannot check this, because most tests bind the provider to a
name first (``provider = test_domain.databases["default"]``) and read members off
the name. The guard parses every module under ``tests/``. It tracks a provider
that a statement binds to a name: an assignment (tuple unpacking and aliases
included), a walrus, ``with ... as`` or a loop over ``.values()``/``.items()``.
It follows that name into the functions and lambdas nested in the scope. It also
follows a fixture into the tests and fixtures that take it. A callee may read an
adapter member the guard cannot see, so the guard flags a provider passed to a
call. The guard does not follow an alias of the container itself
(``databases = domain.databases``).
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

pytestmark = pytest.mark.no_test_domain

TESTS_ROOT = Path(__file__).resolve().parent

# The members the provider service keeps, plus ``managed`` and ``owns``. The
# service does not keep those two, but the framework reads them for now. Every
# other member belongs to the adapter.
ALLOWED = frozenset(
    {
        "name",
        "config",
        "capabilities",
        "raw",
        "ping",
        "health",
        "get_connection",
        "clear",
        "managed",
        "owns",
        "_adapter",
    }
)

_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_REFLECTION_BUILTINS = frozenset({"getattr", "setattr", "delattr", "hasattr"})
# ``patch.object``, ``monkeypatch.setattr`` and ``monkeypatch.delattr``.
_REFLECTION_METHODS = frozenset({"object", "setattr", "delattr"})
# Calls that may take the provider itself, because they read no member off it.
_SAFE_CALLEES = frozenset({"isinstance", "type", "id", "provider_adapter"})


def _is_container(node: ast.AST) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == "databases"


def is_provider_expr(node: ast.AST | None) -> bool:
    """Return whether ``node`` is ``<expr>.databases[...]`` or ``<expr>.databases.get(...)``."""
    if isinstance(node, ast.Subscript):
        return _is_container(node.value)
    if isinstance(node, ast.Call):
        func = node.func
        return (
            isinstance(func, ast.Attribute)
            and func.attr == "get"
            and _is_container(func.value)
        )
    return False


def _is_container_call(node: ast.AST, method: str) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == method
        and _is_container(node.func.value)
    )


def _scope_nodes(scope: ast.AST) -> Iterator[ast.AST]:
    """Yield every node in ``scope`` outside the bodies of nested functions and lambdas."""
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, _SCOPES):
            stack.extend(ast.iter_child_nodes(node))


def _bound_pairs(node: ast.AST) -> list[tuple[ast.AST, ast.AST]]:
    """Return the ``(target, value)`` pairs an assignment, walrus or ``with`` binds."""
    if isinstance(node, ast.Assign):
        return [(target, node.value) for target in node.targets]
    if isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
        return [(node.target, node.value)]
    if isinstance(node, ast.withitem) and node.optional_vars is not None:
        return [(node.optional_vars, node.context_expr)]
    return []


def _pair_names(target: ast.AST, value: ast.AST, tracked: set[str]) -> list[str]:
    """Return the names in ``target`` that ``value`` binds to a provider, unpacking tuples."""
    if isinstance(target, ast.Name):
        return [target.id] if _is_provider_value(value, tracked) else []
    if (
        isinstance(target, (ast.Tuple, ast.List))
        and isinstance(value, (ast.Tuple, ast.List))
        and len(target.elts) == len(value.elts)
    ):
        return [
            name
            for sub_target, sub_value in zip(target.elts, value.elts, strict=True)
            for name in _pair_names(sub_target, sub_value, tracked)
        ]
    return []


def _assign_names(node: ast.AST, tracked: set[str]) -> list[str]:
    return [
        name
        for target, value in _bound_pairs(node)
        for name in _pair_names(target, value, tracked)
    ]


def _loop_names(node: ast.AST) -> list[str]:
    """Return the provider names a loop or comprehension binds from ``.values()`` or ``.items()``."""
    if not isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
        return []
    target = node.target
    if _is_container_call(node.iter, "values") and isinstance(target, ast.Name):
        return [target.id]
    if (
        _is_container_call(node.iter, "items")
        and isinstance(target, ast.Tuple)
        and len(target.elts) == 2
        and isinstance(target.elts[1], ast.Name)
    ):
        return [target.elts[1].id]
    return []


def _tracked_names(nodes: list[ast.AST], inherited: set[str]) -> set[str]:
    """Return the names bound to a provider in ``nodes``, added to ``inherited``.

    The search repeats until a pass finds no new name. ``q = p`` then tracks ``q``
    once ``p`` is tracked.
    """
    tracked = set(inherited)
    while True:
        found = tracked | {
            name
            for node in nodes
            for name in _assign_names(node, tracked) + _loop_names(node)
        }
        if found == tracked:
            return tracked
        tracked = found


def _params(scope: ast.AST) -> set[str]:
    if not isinstance(scope, _SCOPES):
        return set()
    args = scope.args
    every = [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]
    return {arg.arg for arg in every if arg is not None}


def _fixture_params(scope: ast.AST) -> set[str]:
    """Return the parameters pytest fills with fixtures: those with no default, except ``*args`` and ``**kwargs``."""
    if not isinstance(scope, _FUNCTIONS):
        return set()
    args = scope.args
    positional = [*args.posonlyargs, *args.args]
    required = positional[: len(positional) - len(args.defaults)]
    required += [
        arg
        for arg, default in zip(args.kwonlyargs, args.kw_defaults, strict=True)
        if default is None
    ]
    return {arg.arg for arg in required}


def _local_names(scope: ast.AST, nodes: list[ast.AST]) -> set[str]:
    """Return the names ``scope`` binds itself, which hide the same name in an outer scope."""
    stored = {
        node.id
        for node in nodes
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
    }
    return stored | _params(scope)


def _is_provider_value(node: ast.AST, tracked: set[str]) -> bool:
    if isinstance(node, ast.NamedExpr):
        node = node.value
    if isinstance(node, ast.Name):
        return node.id in tracked
    return is_provider_expr(node)


def _is_reflection(func: ast.AST) -> bool:
    if isinstance(func, ast.Name):
        return func.id in _REFLECTION_BUILTINS
    return isinstance(func, ast.Attribute) and func.attr in _REFLECTION_METHODS


def _reflected_member(call: ast.Call, tracked: set[str]) -> str | None:
    """Return the disallowed member that ``getattr(provider, "<member>")`` or a similar call names."""
    if not _is_reflection(call.func) or len(call.args) < 2:
        return None
    target, member = call.args[0], call.args[1]
    if not (isinstance(member, ast.Constant) and isinstance(member.value, str)):
        return None
    if member.value in ALLOWED or not _is_provider_value(target, tracked):
        return None
    return member.value


def _callee_name(func: ast.AST) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return "<call>"


def _passed_provider(call: ast.Call, tracked: set[str]) -> str | None:
    """Return ``passed to <callee>`` when a call takes the provider as an argument."""
    callee = _callee_name(call.func)
    if callee in _SAFE_CALLEES or _is_reflection(call.func):
        return None
    arguments = [*call.args, *(keyword.value for keyword in call.keywords)]
    if any(_is_provider_value(argument, tracked) for argument in arguments):
        return f"passed to {callee}"
    return None


def _flagged_member(node: ast.AST, tracked: set[str]) -> str | None:
    if isinstance(node, ast.Attribute):
        if node.attr not in ALLOWED and _is_provider_value(node.value, tracked):
            return node.attr
        return None
    if isinstance(node, ast.Call):
        return _reflected_member(node, tracked) or _passed_provider(node, tracked)
    return None


def _is_fixture(func: ast.AST) -> bool:
    if not isinstance(func, _FUNCTIONS):
        return False
    for decorator in func.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if isinstance(target, ast.Name) and target.id == "fixture":
            return True
        if isinstance(target, ast.Attribute) and target.attr == "fixture":
            return True
    return False


def _fixture_name(func: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """Return the name a test requests the fixture by: ``name=`` if given, else the function name."""
    for decorator in func.decorator_list:
        if isinstance(decorator, ast.Call):
            for keyword in decorator.keywords:
                if keyword.arg == "name" and isinstance(keyword.value, ast.Constant):
                    return str(keyword.value.value)
    return func.name


def _returns_provider(func: ast.AST, inherited: set[str]) -> bool:
    """Return whether a ``return`` or ``yield`` in ``func`` gives back a provider.

    ``inherited`` names the provider fixtures the function takes as parameters. A
    fixture that returns one of them also gives back a provider.
    """
    nodes = list(_scope_nodes(func))
    tracked = _tracked_names(nodes, inherited)
    return any(
        isinstance(node, (ast.Return, ast.Yield))
        and node.value is not None
        and _is_provider_value(node.value, tracked)
        for node in nodes
    )


def _fixture_reach(path: Path) -> Path:
    """Return the file or directory whose tests can request a fixture defined in ``path``."""
    return path.parent if path.name == "conftest.py" else path


def _shared_reach(first: Path, second: Path) -> Path | None:
    """Return the narrower of two fixture reaches when one contains the other, else ``None``."""
    if first == second or first in second.parents:
        return second
    if second in first.parents:
        return first
    return None


def _provider_reaches(
    func: ast.AST, reach: Path, known: dict[str, list[Path]]
) -> list[Path]:
    """Return where ``func``, a fixture visible at ``reach``, hands a test a provider.

    A parameter of ``func`` can name another provider fixture. Pytest resolves it
    from the path of the test that requests it. The parameter counts only where
    that provider fixture is also visible.
    """
    if _returns_provider(func, set()):
        return [reach]
    reaches: list[Path] = []
    for name in sorted(_fixture_params(func) & known.keys()):
        if not _returns_provider(func, {name}):
            continue
        for provider_reach in known[name]:
            shared = _shared_reach(reach, provider_reach)
            if shared is not None and shared not in reaches:
                reaches.append(shared)
    return reaches


def _discover_fixtures(
    modules: dict[Path, ast.Module], known: dict[str, list[Path]]
) -> dict[str, list[Path]]:
    """Return the fixtures that return a provider, given the provider fixtures in ``known``."""
    fixtures: dict[str, list[Path]] = {}
    for path, tree in modules.items():
        for node in ast.walk(tree):
            if not _is_fixture(node):
                continue
            assert isinstance(node, _FUNCTIONS)
            reaches = fixtures.setdefault(_fixture_name(node), [])
            for reach in _provider_reaches(node, _fixture_reach(path), known):
                if reach not in reaches:
                    reaches.append(reach)
    # Sorted, so the caller's fixed-point check ignores the order reaches were found in.
    return {name: sorted(reaches) for name, reaches in fixtures.items() if reaches}


def provider_fixtures(modules: dict[Path, ast.Module]) -> dict[str, list[Path]]:
    """Return each fixture that hands a test the provider, by name, with where it is visible.

    The search repeats until a pass finds no new fixture. A fixture that returns
    another provider fixture then counts once that fixture counts.
    """
    fixtures: dict[str, list[Path]] = {}
    while True:
        found = _discover_fixtures(modules, fixtures)
        if found == fixtures:
            return fixtures
        fixtures = found


def _requested_fixtures(
    scope: ast.AST, path: Path, fixtures: dict[str, list[Path]]
) -> set[str]:
    """Return the provider fixtures a test or fixture in ``path`` takes as parameters."""
    if not isinstance(scope, _FUNCTIONS):
        return set()
    if not (scope.name.startswith("test") or _is_fixture(scope)):
        return set()
    return {
        name
        for name in _fixture_params(scope) & fixtures.keys()
        if any(reach == path or reach in path.parents for reach in fixtures[name])
    }


def _module_violations(
    tree: ast.Module, path: Path, fixtures: dict[str, list[Path]]
) -> Iterator[tuple[int, str]]:
    # Each scope starts from the names its enclosing scope tracks, less the ones it
    # binds itself, so a closure that reads an outer provider is still checked.
    pending: list[tuple[ast.AST, set[str]]] = [(tree, set())]
    while pending:
        scope, outer = pending.pop()
        nodes = list(_scope_nodes(scope))
        inherited = (outer - _local_names(scope, nodes)) | _requested_fixtures(
            scope, path, fixtures
        )
        tracked = _tracked_names(nodes, inherited)
        for node in nodes:
            member = _flagged_member(node, tracked)
            if member is not None:
                yield node.lineno, member  # type: ignore[attr-defined]
        pending.extend(
            (nested, tracked) for nested in nodes if isinstance(nested, _SCOPES)
        )


def find_violations(modules: dict[Path, str]) -> list[str]:
    """Return one ``path:line: member`` line per adapter member read off the provider.

    ``member`` is ``passed to <callee>`` when a call takes the provider itself.
    """
    trees = {path: ast.parse(source, str(path)) for path, source in modules.items()}
    fixtures = provider_fixtures(trees)
    found = {
        (path, line, member)
        for path, tree in trees.items()
        for line, member in _module_violations(tree, path, fixtures)
    }
    return [f"{path}:{line}: {member}" for path, line, member in sorted(found)]


def _test_modules() -> dict[Path, str]:
    return {
        path.relative_to(TESTS_ROOT.parent): path.read_text(encoding="utf-8")
        for path in sorted(TESTS_ROOT.rglob("*.py"))
    }


def test_tests_read_adapter_members_only_through_the_helper():
    modules = _test_modules()
    # A walk that missed the test tree would find no violations and pass.
    assert len(modules) > 500

    violations = find_violations(modules)

    assert not violations, (
        "These lines read a database adapter member off the provider. "
        "Take the adapter from tests.shared.provider_adapter instead:\n"
        + "\n".join(violations)
    )


def _check(source: str) -> list[str]:
    return find_violations({Path("tests/example_test.py"): source})


def _members(source: str) -> list[str]:
    return [violation.rsplit(": ", 1)[1] for violation in _check(source)]


@pytest.mark.parametrize(
    "source, member",
    [
        ('def test(d):\n    d.databases["default"]._engine\n', "_engine"),
        ('def test(d):\n    d.databases.get("default").dao_for(X)\n', "dao_for"),
        (
            'def test(d):\n    p = d.databases["default"]\n    p._metadata\n',
            "_metadata",
        ),
        ('def test(d):\n    p: Any = d.databases["x"]\n    p.collation\n', "collation"),
        ('def test(d):\n    (p := d.databases["x"])._databases\n', "_databases"),
        (
            "def test(d):\n    for p in d.databases.values():\n        p.close()\n",
            "close",
        ),
        (
            "def test(d):\n    for n, p in d.databases.items():\n        p.is_alive = 1\n",
            "is_alive",
        ),
        (
            "def test(d):\n    [p._engine for p in d.databases.values()]\n",
            "_engine",
        ),
        ('def test(d):\n    d.databases["default"]._engine = None\n', "_engine"),
        (
            'def test(d):\n    getattr(d.databases["default"], "_engine", None)\n',
            "_engine",
        ),
        (
            'def test(d, mp):\n    p = d.databases["x"]\n    mp.setattr(p, "_engine", 1)\n',
            "_engine",
        ),
        (
            'def test(d):\n    p = d.databases["x"]\n    patch.object(p, "model_for")\n',
            "model_for",
        ),
        ('lambda d: d.databases["default"].dao_for(X)\n', "dao_for"),
        ('p = d.databases["default"]\np._engine\n', "_engine"),
        ('setattr(d.databases["x"], "_engine", 1)\n', "_engine"),
        ('delattr(d.databases["x"], "_engine")\n', "_engine"),
        ('hasattr(d.databases["x"], "_engine")\n', "_engine"),
        ('mp.delattr(d.databases["x"], "_engine")\n', "_engine"),
        ('with d.databases["x"] as p:\n    p._engine\n', "_engine"),
        ('a, p = 1, d.databases["x"]\np._engine\n', "_engine"),
        ('p = d.databases["x"]\nq = p\nq._engine\n', "_engine"),
        # A closure reads the provider its enclosing function bound.
        (
            'def test(d):\n    p = d.databases["x"]\n    def f():\n        p._engine\n',
            "_engine",
        ),
        (
            'def test(d):\n    p = d.databases["x"]\n    f = lambda: p._engine\n',
            "_engine",
        ),
        ('p = d.databases["x"]\ndef test():\n    p._engine\n', "_engine"),
        # A callee the guard cannot see into may read an adapter member.
        ('p = d.databases["x"]\ncolumn_type(p, "t")\n', "passed to column_type"),
        ('helper(provider=d.databases["x"])\n', "passed to helper"),
        ('self.check(d.databases["x"])\n', "passed to check"),
        ('(lambda p: p)(d.databases["x"])\n', "passed to <call>"),
    ],
)
def test_guard_flags_adapter_member(source, member):
    assert _members(source) == [member]


@pytest.mark.parametrize(
    "source",
    [
        'def test(d):\n    d.databases["default"].ping()\n',
        'def test(d):\n    d.databases["default"]._adapter._engine\n',
        'def test(d):\n    p = d.databases["default"]\n    p.health(); p.managed; p.owns\n',
        "def test(d):\n    for p in d.databases.values():\n        p.ping = None\n",
        'def test(d):\n    getattr(d.databases["default"], "capabilities")\n',
        'def test():\n    registry.databases.get("sqlite")(n, d, c).dao_for\n',
        "def test(d):\n    d.databases._databases.items()\n",
        'def test(d):\n    provider_adapter(d, "default")._engine\n',
        "def test(d):\n    for name in d.databases.keys():\n        name.upper()\n",
        # The name is bound in one function and read in another.
        'def a(d):\n    p = d.databases["x"]\n\ndef b(p):\n    p._engine\n',
        # A nested function that binds the name itself hides the outer provider.
        'def a(d):\n    p = d.databases["x"]\n    def b(p):\n        p._engine\n',
        'def a(d):\n    p = d.databases["x"]\n    def b():\n        p = o\n        p._engine\n',
        'isinstance(d.databases["x"], X); type(d.databases["x"]); id(d.databases["x"])\n',
        'p = d.databases["x"]\nprovider_adapter(d, "x")._engine; isinstance(p, X)\n',
        'getattr(d.databases["x"], member)\n',
        'getattr(d.databases["x"])\n',
        "for a, b, c in d.databases.items():\n    c._engine\n",
        'a, p = d.databases["x"], 1, 2\np._engine\n',
    ],
)
def test_guard_passes_allowed_access(source):
    assert _check(source) == []


def test_guard_reports_path_line_and_member():
    source = 'def test(d):\n    p = d.databases["default"]\n\n    p._engine\n'

    assert _check(source) == ["tests/example_test.py:4: _engine"]


def test_guard_sorts_violations_and_reports_each_once():
    modules = {
        Path("tests/b.py"): 'p = d.databases["x"]\np._metadata\np._engine; p._engine\n',
        Path("tests/a.py"): 'd.databases["x"].close()\n',
    }

    assert find_violations(modules) == [
        "tests/a.py:1: close",
        "tests/b.py:2: _metadata",
        "tests/b.py:3: _engine",
    ]


_FIXTURE = """
import pytest

@pytest.fixture
def provider(test_domain):
    return test_domain.databases["default"]
"""


def test_guard_follows_a_fixture_into_the_tests_that_take_it():
    modules = {
        Path("tests/pkg/conftest.py"): _FIXTURE,
        Path(
            "tests/pkg/sub/test_a.py"
        ): "def test_a(provider):\n    provider._engine\n",
        # Outside the conftest's directory the same name is another fixture.
        Path("tests/other/test_b.py"): "def test_b(provider):\n    provider._engine\n",
        # A plain helper with that parameter name is not given the fixture.
        Path("tests/pkg/test_c.py"): "def helper(provider):\n    provider._engine\n",
    }

    assert find_violations(modules) == ["tests/pkg/sub/test_a.py:2: _engine"]


@pytest.mark.parametrize(
    "fixture, test",
    [
        (
            '@fixture\ndef provider(d):\n    return d.databases["x"]\n',
            "def test_a(provider):\n    provider._engine\n",
        ),
        (
            '@pytest.fixture(scope="module")\ndef provider(d):\n    return d.databases["x"]\n',
            "def test_a(provider):\n    provider._engine\n",
        ),
        (
            '@pytest.fixture\ndef provider(d):\n    yield d.databases["x"]\n',
            "def test_a(provider):\n    provider._engine\n",
        ),
        (
            '@pytest.fixture\ndef provider(d):\n    p = d.databases["x"]\n    yield p\n',
            "def test_a(provider):\n    provider._engine\n",
        ),
        (
            '@pytest.fixture\ndef provider(d):\n    p = d.databases["x"]\n    return p\n',
            "def test_a(*, provider):\n    provider._engine\n",
        ),
        (
            '@pytest.fixture\ndef provider(d):\n    return d.databases["x"]\n',
            "def test_a(provider, /):\n    provider._engine\n",
        ),
        (
            '@pytest.fixture(name="pv")\ndef _pv(d):\n    return d.databases["x"]\n',
            "def test_a(pv):\n    pv._engine\n",
        ),
        # One fixture takes another and reads the adapter off it.
        (
            '@pytest.fixture\ndef provider(d):\n    return d.databases["x"]\n',
            "@pytest.fixture\ndef engine(provider): return provider._engine\n",
        ),
        # A fixture that takes the provider fixture and hands it on.
        (
            (
                '@pytest.fixture\ndef provider(d):\n    return d.databases["x"]\n\n'
                "@pytest.fixture\ndef relayed(provider):\n    return provider\n"
            ),
            "def test_a(relayed):\n    relayed._engine\n",
        ),
        (
            (
                '@pytest.fixture\ndef provider(d):\n    return d.databases["x"]\n\n'
                "@pytest.fixture\ndef relayed(provider):\n    return provider\n\n"
                "@pytest.fixture\ndef relayed2(relayed):\n    return relayed\n"
            ),
            "def test_a(relayed2):\n    relayed2._engine\n",
        ),
        (
            (
                '@pytest.fixture\ndef provider(d):\n    return d.databases["x"]\n\n'
                "@pytest.fixture\ndef relayed(provider):\n    p = provider\n    yield p\n"
            ),
            "def test_a(relayed):\n    relayed._engine\n",
        ),
    ],
)
def test_guard_follows_each_fixture_form(fixture, test):
    modules = {
        Path("tests/conftest.py"): fixture,
        Path("tests/test_a.py"): test,
    }

    assert find_violations(modules) == ["tests/test_a.py:2: _engine"]


@pytest.mark.parametrize(
    "fixture",
    [
        # Not a fixture, so a test parameter of that name is something else.
        'def provider(d):\n    return d.databases["x"]\n',
        '@other\ndef provider(d):\n    return d.databases["x"]\n',
        "@pytest.fixture\ndef provider(d):\n    return d\n",
        "@pytest.fixture\ndef provider(d):\n    yield\n",
    ],
)
def test_guard_ignores_a_parameter_no_provider_fixture_supplies(fixture):
    modules = {
        Path("tests/conftest.py"): fixture,
        Path("tests/test_a.py"): "def test_a(provider):\n    provider._engine\n",
    }

    assert find_violations(modules) == []


def test_guard_scopes_a_module_fixture_to_its_module():
    modules = {
        Path("tests/test_a.py"): _FIXTURE + "\ndef test_a(provider):\n    provider.x\n",
        Path("tests/test_b.py"): "def test_b(provider):\n    provider.x\n",
    }

    assert find_violations(modules) == ["tests/test_a.py:9: x"]


def test_guard_does_not_relay_a_fixture_hidden_from_the_relay():
    modules = {
        Path("tests/a/conftest.py"): _FIXTURE,
        Path("tests/b/conftest.py"): (
            "import pytest\n\n"
            "@pytest.fixture\ndef relayed(provider):\n    return provider\n"
        ),
        Path("tests/b/test_b.py"): "def test_b(relayed):\n    relayed._engine\n",
    }

    assert find_violations(modules) == []


def test_guard_relays_a_provider_visible_only_below_the_relay():
    modules = {
        Path("tests/conftest.py"): (
            "import pytest\n\n"
            "@pytest.fixture\ndef relayed(provider):\n    return provider\n"
        ),
        Path("tests/a/conftest.py"): _FIXTURE,
        Path("tests/a/test_a.py"): "def test_a(relayed):\n    relayed._engine\n",
        # Here the relay's ``provider`` parameter is some other fixture.
        Path("tests/test_b.py"): "def test_b(relayed):\n    relayed._engine\n",
    }

    assert find_violations(modules) == ["tests/a/test_a.py:2: _engine"]


@pytest.mark.parametrize(
    "relay",
    [
        "@pytest.fixture\ndef relayed(provider):\n    return provider.name\n",
        "@pytest.fixture\ndef relayed(provider):\n    return 1\n",
        "@pytest.fixture\ndef relayed(provider):\n    yield\n",
        # Two fixtures that relay each other end without a provider.
        (
            "@pytest.fixture\ndef relayed(other):\n    return other\n\n"
            "@pytest.fixture\ndef other(relayed):\n    return relayed\n"
        ),
    ],
)
def test_guard_ignores_a_relay_that_hands_back_no_provider(relay):
    modules = {
        Path("tests/conftest.py"): _FIXTURE + "\n" + relay,
        Path("tests/test_a.py"): "def test_a(relayed):\n    relayed._engine\n",
    }

    assert find_violations(modules) == []


def test_guard_stops_when_two_relays_reach_each_other_in_turn():
    modules = {
        Path("tests/conftest.py"): (
            "import pytest\n\n"
            "@pytest.fixture\ndef a(b):\n    return b\n\n"
            "@pytest.fixture\ndef b(a):\n    return a\n"
        ),
        Path("tests/left/conftest.py"): (
            '@pytest.fixture\ndef a(d):\n    return d.databases["x"]\n'
        ),
        Path("tests/right/conftest.py"): (
            '@pytest.fixture\ndef b(d):\n    return d.databases["x"]\n'
        ),
        Path("tests/left/test_l.py"): "def test_l(b):\n    b._engine\n",
        Path("tests/right/test_r.py"): "def test_r(a):\n    a._engine\n",
    }

    assert find_violations(modules) == [
        "tests/left/test_l.py:2: _engine",
        "tests/right/test_r.py:2: _engine",
    ]


@pytest.mark.parametrize(
    "fixture, test",
    [
        # pytest leaves a parameter with a default alone, so it keeps the default.
        (
            "@pytest.fixture\ndef relayed(provider=None):\n    return provider\n",
            "def test_a(relayed):\n    relayed._engine\n",
        ),
        (
            "@pytest.fixture\ndef relayed(*, provider=None):\n    return provider\n",
            "def test_a(relayed):\n    relayed._engine\n",
        ),
        ("", "def test_a(provider=None):\n    provider._engine\n"),
    ],
)
def test_guard_ignores_a_parameter_with_a_default(fixture, test):
    modules = {
        Path("tests/conftest.py"): _FIXTURE + "\n" + fixture,
        Path("tests/test_a.py"): test,
    }

    assert find_violations(modules) == []
