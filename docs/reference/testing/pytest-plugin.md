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
| `--protean-env=<name>` | `test` | Sets `PROTEAN_ENV` before pytest loads the initial `conftest.py` files, so the matching `[<name>]` overlay in `domain.toml` applies when the domain is constructed at import time. |
| `--update-snapshots` | off | Causes `assert_snapshot()` calls to regenerate their reference files instead of comparing. |

The plugin sets `PROTEAN_ENV` to the first of these values that exists:

1. The value passed with `--protean-env`, on the command line, in pytest's
   `addopts` or in `PYTEST_ADDOPTS`.
2. The `PROTEAN_ENV` already set in the shell, or by a plugin such as
   pytest-env.
3. The option's default.

A blank `--protean-env=` counts as not passed. An empty `PROTEAN_ENV` in the
shell selects the base configuration. `protean verify` ignores the option and
runs the tests under [its own `--env`](../cli/verify.md#options).

In a project that turns off plugin autoloading, load the plugin with
`-p protean`. When a `conftest.py` registers it through `pytest_plugins`
instead, pytest loads the plugin after that file. A domain the same
`conftest.py` imports at module level then applies the overlay that the shell's
`PROTEAN_ENV` names, or the base configuration when the shell sets none.

A `conftest.py` that assigns `os.environ["PROTEAN_ENV"]` replaces the value the
plugin set. `os.environ.setdefault("PROTEAN_ENV", ...)` there has no effect
when the plugin loads first, because the plugin has already set the variable. In a
`conftest.py` that registers the plugin through `pytest_plugins`, `setdefault` sets the
variable when the shell sets none. The plugin keeps a value that this `conftest.py` sets
or assigns, unless you pass `--protean-env`. The option then replaces the value.

## Registered markers

The plugin registers these markers so `--strict-markers` accepts them
without configuration:

| Marker | Intent |
|---|---|
| `domain` | Pure domain logic tests (no DB) |
| `application` | Command handler tests (with DB) |
| `integration` | Cross-domain event/projection tests |
| `slow` | Slow-running tests |
| `bdd` | Behavior-driven tests |

Markers are tags for filtering with `-m`; they do not change test
behavior on their own.

## Domain fixtures

The plugin defines no domain fixture. Application tests build the domain
lifecycle with [`DomainFixture`](../api/testing.md#domainfixture).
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
applications. See [Testing Protean](../../project/contributing/testing.md)
for details.
