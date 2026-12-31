# Pytest Plugin

The plugin is installed with Protean, and pytest loads it automatically through the `pytest11` entry point. You do not need to register it in `conftest.py`.

To switch environments via `--protean-env`, see [Dual-Mode Testing](https://docs.proteanhq.com/dev/guides/testing/#dual-mode-testing). For `DomainFixture` and `conftest.py` recipes, see [Fixtures and Patterns](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/index.md).

## CLI options

| Option                 | Default | Effect                                                                                                                                                                             |
| ---------------------- | ------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--protean-env=<name>` | `test`  | Sets `PROTEAN_ENV` before pytest loads the initial `conftest.py` files, so the matching `[<name>]` overlay in `domain.toml` applies when the domain is constructed at import time. |
| `--update-snapshots`   | off     | Causes `assert_snapshot()` calls to regenerate their reference files instead of comparing.                                                                                         |

The plugin sets `PROTEAN_ENV` to the first of these values that exists:

1. The value passed with `--protean-env`, on the command line, in pytest's `addopts` or in `PYTEST_ADDOPTS`.
1. The `PROTEAN_ENV` already set in the shell, or by a plugin such as pytest-env.
1. The option's default.

A blank `--protean-env=` counts as not passed. An empty `PROTEAN_ENV` in the shell selects the base configuration. `protean verify` ignores the option and runs the tests under [its own `--env`](https://docs.proteanhq.com/dev/reference/cli/verify/#options).

In a project that turns off plugin autoloading, load the plugin with `-p protean`. When a `conftest.py` registers it through `pytest_plugins` instead, pytest loads the plugin after that file. A domain the same `conftest.py` imports at module level then applies the overlay that the shell's `PROTEAN_ENV` names, or the base configuration when the shell sets none.

A `conftest.py` that assigns `os.environ["PROTEAN_ENV"]` replaces the value the plugin set. `os.environ.setdefault("PROTEAN_ENV", ...)` there has no effect when the plugin loads first, because the plugin has already set the variable. In a `conftest.py` that registers the plugin through `pytest_plugins`, `setdefault` sets the variable when the shell sets none. The plugin keeps a value that this `conftest.py` sets or assigns, unless you pass `--protean-env`. The option then replaces the value.

## Registered markers

The plugin registers these markers so `--strict-markers` accepts them without configuration:

| Marker        | Intent                              |
| ------------- | ----------------------------------- |
| `domain`      | Pure domain logic tests (no DB)     |
| `application` | Command handler tests (with DB)     |
| `integration` | Cross-domain event/projection tests |
| `slow`        | Slow-running tests                  |
| `bdd`         | Behavior-driven tests               |

Markers are tags for filtering with `-m`; they do not change test behavior on their own.

## Domain fixtures

The plugin defines no domain fixture. Application tests build the domain lifecycle with [`DomainFixture`](https://docs.proteanhq.com/dev/reference/api/testing/#domainfixture). The `test_domain` fixture of the deprecated `adapter_conformance` plugin is described in [Adapter Conformance Testing](https://docs.proteanhq.com/dev/reference/testing/conformance/#pytest-plugin).

## Query-shape assertions

Four context managers observe the SQL a block issues against a SQLAlchemy backend, to catch query-cost regressions in tests. Three assert query count and shape; `capture_queries` yields the raw statements for custom assertions such as insert ordering. They are no-ops when no SQLAlchemy engine is resolved (e.g. the in-memory adapter). See [Test Query Shape](https://docs.proteanhq.com/dev/guides/testing/query-shape-tests/index.md) for usage.

## assert_query_count

```
assert_query_count(expected: int, engine: Engine | None = None) -> Iterator[list[str]]
```

Assert that the block issues exactly `expected` queries.

A query is a data round trip (`SELECT`, `INSERT`, `UPDATE`, `DELETE` or `WITH`). Connection setup (`PRAGMA`, `SET`) and transaction control do not count. Adapters that issue per-connection pragmas then do not inflate the count. The assertion catches extra round trips, such as a `count_by_status` loop per status or a 1+N find-and-claim.

The yielded list holds every captured statement, so a test can inspect pragmas and transaction control too. The failure message lists only the counted queries. The check does nothing when no SQLAlchemy engine resolves.

## assert_no_subquery_wrap

```
assert_no_subquery_wrap(engine: Engine | None = None) -> Iterator[list[str]]
```

Fail if any query wraps a `count` around a subquery.

The check catches the `SELECT count(*) FROM (SELECT ... ) AS anon_1` shape. A plain `.limit(1).all().total` emits that shape where a flat `SELECT count(*)` would do. It does nothing when no SQLAlchemy engine resolves.

## assert_no_overfetch

```
assert_no_overfetch(expected_returned: int, ratio: float = 1.5, engine: Engine | None = None) -> Iterator[list[tuple[str, Any]]]
```

Fail if any `LIMIT` exceeds `expected_returned * ratio`.

The check catches over-fetch such as `min(limit * 3, 1000)`, which pulls far more rows than the caller needs. `ratio` is the tolerated headroom over the expected row count. LIMIT values count whether they render as literals or as bound parameters. The check does nothing when no SQLAlchemy engine resolves.

## capture_queries

```
capture_queries(engine: Engine | None = None) -> Iterator[list[tuple[str, Any]]]
```

Capture `(statement, parameters)` for each query in the block.

The context manager makes no assertion of its own. A test makes a custom one on the yielded list, for example that a parent table's `INSERT` comes before a child table's. The list stays empty when no SQLAlchemy engine resolves, as with the in-memory adapter or no domain bound. A caller must guard on that case. Mark the test with `@pytest.mark.database` or a backend marker. The test then runs where the assertion applies.

## Framework development

Protean's contributors use the `protean test` CLI command to run Protean's own test suite across adapter configurations. It is not intended for user applications. See [Testing Protean](https://docs.proteanhq.com/dev/project/contributing/testing/index.md) for details.
