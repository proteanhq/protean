# Pytest Plugin

The plugin is installed with Protean, and pytest loads it automatically through
the `pytest11` entry point. You do not need to register it in `conftest.py`.

To switch environments via `--protean-env`, see
[Dual-Mode Testing](../../guides/testing/index.md#dual-mode-testing). For
`DomainFixture` and `conftest.py` recipes, see
[Fixtures and Patterns](../../guides/testing/fixtures-and-patterns.md).

## CLI options

| Option | Default | Effect |
|---|---|---|
| `--protean-env=<name>` | `test` | Sets `PROTEAN_ENV` before test collection, unless the shell already set it, so the matching `[<name>]` overlay in `domain.toml` applies when the domain is constructed at import time. |
| `--update-snapshots` | off | Causes `assert_snapshot()` calls to regenerate their reference files instead of comparing. |

## Registered markers

The plugin registers these markers so `--strict-markers` accepts them
without configuration:

| Marker | Intent |
|---|---|
| `domain` | Pure domain logic tests, no database |
| `application` | Command/event handler tests, uses database |
| `integration` | Cross-aggregate tests with real adapters |
| `slow` | Tests taking more than a second or two |
| `bdd` | Behavior-driven scenarios |

Markers are tags for filtering with `-m`; they do not change test
behavior on their own.

## Domain fixtures

The plugin defines no domain fixture. Application tests build the domain
lifecycle with [`DomainFixture`](../../guides/testing/fixtures-and-patterns.md#domainfixture).
The `test_domain` fixture of the deprecated `adapter_conformance` plugin is
described in [Adapter Conformance Testing](./conformance.md#pytest-plugin).

## Query-shape assertions

Four context managers observe the SQL a block issues against a SQLAlchemy
backend, to catch query-cost regressions in tests. Three assert query count and
shape; `capture_queries` yields the raw statements for custom assertions such as
insert ordering. They are no-ops when no SQLAlchemy engine is resolved (e.g. the
in-memory adapter). See
[Test Query Shape](../../guides/testing/query-shape-tests.md) for usage.

::: protean.integrations.pytest.assert_query_count
    options:
      show_root_heading: true
      show_source: false

::: protean.integrations.pytest.assert_no_subquery_wrap
    options:
      show_root_heading: true
      show_source: false

::: protean.integrations.pytest.assert_no_overfetch
    options:
      show_root_heading: true
      show_source: false

::: protean.integrations.pytest.capture_queries
    options:
      show_root_heading: true
      show_source: false

## Framework development

Protean's contributors use the `protean test` CLI command to run Protean's own
test suite across adapter configurations. It is not intended for user
applications. See [Testing Protean](../../community/contributing/testing.md)
for details.
