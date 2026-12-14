"""Context managers that assert the shape and number of SQL queries in a block.

They listen to SQLAlchemy's ``before_cursor_execute`` event to see the SQL a
block issues. A test then catches a query-cost regression (an extra round trip,
a subquery-wrapped count, over-fetching) deterministically, without a
timing-based benchmark::

    from protean.integrations.pytest import assert_query_count

    def test_poll_issues_one_query(outbox_repo):
        with assert_query_count(1):
            outbox_repo.find_unprocessed(limit=10)

They work with SQLAlchemy only. When the active provider has no SQLAlchemy
engine, as with the in-memory adapter, they do nothing and assert nothing. Put
``@pytest.mark.database`` or a backend marker on a test that relies on them.
The test then runs against a real SQL backend, where the assertion applies.

The engine comes from the active domain (``current_domain``) by default. Pass
``engine=`` for a test that manages its own domain or runs against a
non-default provider.
"""

import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from protean.exceptions import ConfigurationError
from protean.utils.globals import current_domain

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

# Matches ``SELECT count(*) FROM (SELECT ... ) AS anon_1``, a count wrapped around
# a full subquery. SQLAlchemy's ``Query.count()`` emits this SQL.
SUBQUERY_WRAP_PATTERN = re.compile(
    r"SELECT\s+count\(\*\).*\bFROM\s*\(\s*SELECT\b",
    re.IGNORECASE | re.DOTALL,
)

# Matches the token after ``LIMIT``: a literal integer, a named bind parameter
# (``%(name)s`` or ``:name``), or a positional placeholder (``?`` or ``%s``).
# SQLAlchemy renders LIMIT as a bound parameter on most dialects, so matching
# literals alone would miss real over-fetch.
LIMIT_PATTERN = re.compile(r"\bLIMIT\s+(\d+|%\(\w+\)s|:\w+|\?|%s)", re.IGNORECASE)
_NAMED_PARAM_PATTERN = re.compile(r"%\((\w+)\)s|:(\w+)")
_PLACEHOLDER_PATTERN = re.compile(r"\?|%s")

_QUERY_VERBS = ("SELECT", "INSERT", "UPDATE", "DELETE", "WITH")


def _is_query(statement: str) -> bool:
    return statement.lstrip().upper().startswith(_QUERY_VERBS)


def _limit_values(statement: str, parameters: Any) -> Iterator[int]:
    """Yield each LIMIT value in ``statement`` that resolves to an ``int``.

    A named parameter (``%(name)s`` or ``:name``) resolves against a dict, and a
    positional one (``?`` or ``%s``) by index against a sequence. A LIMIT that
    does not resolve to an ``int`` is skipped and never guessed.
    """
    for match in LIMIT_PATTERN.finditer(statement):
        value = _resolve_limit_token(statement, match, parameters)
        if value is not None:
            yield value


def _resolve_limit_token(
    statement: str, match: re.Match[str], parameters: Any
) -> int | None:
    """Return the ``int`` that one LIMIT match stands for, or None if unresolved."""
    token = match.group(1)
    if token.isdigit():
        return int(token)

    named = _NAMED_PARAM_PATTERN.fullmatch(token)
    if named is not None and isinstance(parameters, dict):
        value = parameters.get(named.group(1) or named.group(2))
        return value if isinstance(value, int) else None

    if isinstance(parameters, (list, tuple)):
        index = len(_PLACEHOLDER_PATTERN.findall(statement[: match.start()]))
        if index < len(parameters):
            value = parameters[index]
            return value if isinstance(value, int) else None
    return None


def _resolve_engine(engine: "Engine | None") -> "Engine | None":
    """Return ``engine``, or else the engine of the active domain's default provider.

    The result is None when no SQLAlchemy engine is available, as with the
    in-memory adapter or no domain bound, and the assertions then do nothing.
    """
    if engine is not None:
        return engine

    try:
        providers = current_domain.databases
    except (RuntimeError, AttributeError):
        # With no domain bound, the ``current_domain`` proxy fails in one of two
        # ways, depending on its implementation. It resolves to None, so
        # ``.databases`` raises ``AttributeError``. Or the proxy raises
        # ``RuntimeError``.
        return None

    default = providers.get("default")
    return _sqlalchemy_engine(default._adapter) if default is not None else None


def _sqlalchemy_engine(adapter: object) -> "Engine | None":
    """Return the engine of a SQLAlchemy adapter, or None for any other adapter.

    Raises:
        ConfigurationError: The adapter is a SQLAlchemy adapter with no engine.
    """
    try:
        from protean.adapters.database.sqlalchemy import SADatabase  # noqa: PLC0415
    except ImportError:
        # ``sqlalchemy`` is optional. Without it, no adapter has an engine.
        return None

    if not isinstance(adapter, SADatabase):
        return None
    engine: Engine | None = getattr(adapter, "_engine", None)
    if engine is None:
        raise ConfigurationError(
            f"Database provider '{adapter.name}' has no SQLAlchemy engine to "
            f"observe queries on."
        )
    return engine


@contextmanager
def _listen(
    engine: "Engine | None", callback: Callable[[str, Any], None]
) -> Iterator[None]:
    """Call ``callback(statement, parameters)`` for each query in the block.

    A None engine observes nothing, so callers keep working on a backend without
    SQLAlchemy.
    """
    if engine is None:
        yield
        return

    # ``sqlalchemy`` is optional, and the pytest plugin package re-exports this
    # module, so only the real-engine path imports it.
    from sqlalchemy import event  # noqa: PLC0415

    def _before_cursor_execute(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        many: bool,
    ) -> None:
        callback(statement, parameters)

    event.listen(engine, "before_cursor_execute", _before_cursor_execute)
    try:
        yield
    finally:
        event.remove(engine, "before_cursor_execute", _before_cursor_execute)


@contextmanager
def capture_queries(
    engine: "Engine | None" = None,
) -> Iterator[list[tuple[str, Any]]]:
    """Capture ``(statement, parameters)`` for each query in the block.

    The context manager makes no assertion of its own. A test makes a custom one
    on the yielded list, for example that a parent table's ``INSERT`` comes before
    a child table's. The list stays empty when no SQLAlchemy engine resolves, as
    with the in-memory adapter or no domain bound. A caller must guard on that
    case. Mark the test with ``@pytest.mark.database`` or a backend marker. The
    test then runs where the assertion applies.
    """
    resolved = _resolve_engine(engine)
    captured: list[tuple[str, Any]] = []
    with _listen(
        resolved, lambda statement, params: captured.append((statement, params))
    ):
        yield captured


@contextmanager
def assert_query_count(
    expected: int, engine: "Engine | None" = None
) -> Iterator[list[str]]:
    """Assert that the block issues exactly ``expected`` queries.

    A query is a data round trip (``SELECT``, ``INSERT``, ``UPDATE``, ``DELETE`` or
    ``WITH``). Connection setup (``PRAGMA``, ``SET``) and transaction control do
    not count. Adapters that issue per-connection pragmas then do not inflate the
    count. The assertion catches extra round trips, such as a ``count_by_status``
    loop per status or a 1+N find-and-claim.

    The yielded list holds every captured statement, so a test can inspect pragmas
    and transaction control too. The failure message lists only the counted
    queries. The check does nothing when no SQLAlchemy engine resolves.
    """
    resolved = _resolve_engine(engine)
    statements: list[str] = []
    with _listen(resolved, lambda statement, _params: statements.append(statement)):
        yield statements

    if resolved is None:
        return

    queries = [s for s in statements if _is_query(s)]
    actual = len(queries)
    if actual != expected:
        raise AssertionError(
            f"Expected {expected} quer{'y' if expected == 1 else 'ies'}, "
            f"got {actual}:\n" + _format_statements(queries)
        )


@contextmanager
def assert_no_subquery_wrap(
    engine: "Engine | None" = None,
) -> Iterator[list[str]]:
    """Fail if any query wraps a ``count`` around a subquery.

    The check catches the ``SELECT count(*) FROM (SELECT ... ) AS anon_1`` shape. A
    plain ``.limit(1).all().total`` emits that shape where a flat
    ``SELECT count(*)`` would do. It does nothing when no SQLAlchemy engine resolves.
    """
    resolved = _resolve_engine(engine)
    statements: list[str] = []
    with _listen(resolved, lambda statement, _params: statements.append(statement)):
        yield statements

    if resolved is None:
        return

    offenders = [s for s in statements if SUBQUERY_WRAP_PATTERN.search(s)]
    if offenders:
        raise AssertionError(
            f"{len(offenders)} subquery-wrapped count(s) detected:\n"
            + _format_statements(offenders)
        )


@contextmanager
def assert_no_overfetch(
    expected_returned: int,
    ratio: float = 1.5,
    engine: "Engine | None" = None,
) -> Iterator[list[tuple[str, Any]]]:
    """Fail if any ``LIMIT`` exceeds ``expected_returned * ratio``.

    The check catches over-fetch such as ``min(limit * 3, 1000)``, which pulls far
    more rows than the caller needs. ``ratio`` is the tolerated headroom over the
    expected row count. LIMIT values count whether they render as literals or as
    bound parameters. The check does nothing when no SQLAlchemy engine resolves.
    """
    resolved = _resolve_engine(engine)
    executions: list[tuple[str, Any]] = []
    with _listen(
        resolved, lambda statement, params: executions.append((statement, params))
    ):
        yield executions

    if resolved is None:
        return

    threshold = expected_returned * ratio
    offenders: list[tuple[str, int]] = []
    for statement, parameters in executions:
        # A statement can hold a small LIMIT on an inner subquery and an
        # over-fetching LIMIT outside it. The check reads every LIMIT.
        offenders.extend(
            (statement, limit)
            for limit in _limit_values(statement, parameters)
            if limit > threshold
        )

    if offenders:
        raise AssertionError(
            f"Over-fetch detected (expected <= {threshold:g} rows):\n"
            + "\n".join(f"  - LIMIT {limit}: {_trim(s)}" for s, limit in offenders)
        )


def _format_statements(statements: list[str]) -> str:
    return "\n".join(f"  {i + 1}. {_trim(s)}" for i, s in enumerate(statements))


def _trim(statement: str, length: int = 200) -> str:
    collapsed = " ".join(statement.split())
    return collapsed if len(collapsed) <= length else collapsed[:length] + " ..."
