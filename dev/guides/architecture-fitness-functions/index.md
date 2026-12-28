# Architecture fitness functions

Architecture fitness functions are automated, objective, repeatable checks that enforce your architectural decisions on every commit. Protean runs them with `protean check`. The command builds your domain's [Intermediate Representation (IR)](https://docs.proteanhq.com/dev/guides/compose-a-domain/inspecting-the-ir/index.md), the complete structural snapshot of the domain. It then reports every place where the model departs from sound Domain-Driven Design.

Here is how to run the checks, tune severity, suppress findings while you adopt them gradually, wire them into CI, and write your own rules. For the full list of rules see the [Fitness Function Catalog](https://docs.proteanhq.com/dev/reference/fitness-functions/index.md); for the CLI flags and output schema see the [`protean check` reference](https://docs.proteanhq.com/dev/reference/cli/check/index.md).

______________________________________________________________________

## What are architecture fitness functions?

DDD makes structural promises: aggregates are consistency boundaries that reference each other by identity, events are past-tense facts, every command has a handler, bounded contexts don't import each other's infrastructure. These are easy to state and easy to erode as a codebase grows.

Because Protean holds the whole domain as an IR, many of these promises are *decidable*. They can be checked mechanically at build time, with no runtime and no database. `protean check` walks the IR and emits a **diagnostic** for each violation, each carrying a rule `code`, a `category`, a severity `level`, the offending `element`, the reason it fired (`rule.rationale`), and how to fix it (`rule.fix`).

The checks are deterministic: the same domain always produces the same findings in the same order. That makes them safe to gate CI on.

______________________________________________________________________

## Running `protean check`

```
# Check the domain discovered from the current directory
protean check

# Check an explicit domain module
protean check --domain=my_app.domain

# Show only warnings and errors (hide info-level advice)
protean check --level=warning

# One-line summary for scripts
protean check --quiet
```

`protean check` prints a human-readable report by default. The `--level` flag filters what is *displayed*. It never changes the exit code. See [Strictness and CI gating](#strictness-and-ci-gating) below for how the exit code is actually decided.

______________________________________________________________________

## Built-in rules

`protean check` ships the following rules, grouped by category. Each links to its full entry (rationale, fix, and configuration) in the [catalog](https://docs.proteanhq.com/dev/reference/fitness-functions/index.md).

### Aggregate design

| Code                                                                                                                           | Level   | Flags                                                                                                                                                                                                  |
| ------------------------------------------------------------------------------------------------------------------------------ | ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| [`CROSS_AGGREGATE_REFERENCE`](https://docs.proteanhq.com/dev/reference/fitness-functions/#cross-aggregate-reference)           | warning | A `Reference` to another aggregate's root (violates Vernon's Rule 3).                                                                                                                                  |
| [`ES_AGGREGATE_NO_EVENTS`](https://docs.proteanhq.com/dev/reference/fitness-functions/#es-aggregate-no-events)                 | warning | Event-sourced aggregate with no events registered.                                                                                                                                                     |
| [`ES_STATE_CHANGED_OUTSIDE_APPLY`](https://docs.proteanhq.com/dev/reference/fitness-functions/#es-state-changed-outside-apply) | error   | Method of an event-sourced aggregate, or of an entity inside one, that changes a field outside an `@apply` method. Protean raises `IncorrectUsageError` if the method runs outside an `@apply` method. |
| [`POST_INIT_NEVER_CALLED`](https://docs.proteanhq.com/dev/reference/fitness-functions/#post-init-never-called)                 | warning | Aggregate, entity, value object, command, event, query, projection or process manager that defines or inherits `__post_init__`, which Protean never calls.                                             |
| [`ENUM_COMPARED_WITH_RAW_VALUE`](https://docs.proteanhq.com/dev/reference/fitness-functions/#enum-compared-with-raw-value)     | warning | Method that compares an Enum field with a raw value, such as `self.status == "shipped"`.                                                                                                               |
| [`PLAIN_ALIAS_FIELD_TYPE`](https://docs.proteanhq.com/dev/reference/fitness-functions/#plain-alias-field-type)                 | warning | Field whose type uses a plain alias such as `CustomerId = str`. Apart from `dict` keys, the alias is built only from simple types and collections. A module in the domain's folder assigns it.         |
| [`VALUE_OBJECT_ENTITY_MISMATCH`](https://docs.proteanhq.com/dev/reference/fitness-functions/#value-object-entity-mismatch)     | warning | Value object passed to `from_value_object()` that lacks a field of the entity or declares a different type or limit for one.                                                                           |
| [`AGGREGATE_TOO_LARGE`](https://docs.proteanhq.com/dev/reference/fitness-functions/#aggregate-too-large)                       | info    | Aggregate exceeding `[lint].aggregate_size_limit` entities.                                                                                                                                            |
| [`HANDLER_TOO_BROAD`](https://docs.proteanhq.com/dev/reference/fitness-functions/#handler-too-broad)                           | info    | Handler exceeding `[lint].handler_breadth_limit` message types.                                                                                                                                        |
| [`EVENT_WITHOUT_DATA`](https://docs.proteanhq.com/dev/reference/fitness-functions/#event-without-data)                         | info    | Event with no fields.                                                                                                                                                                                  |
| [`AGGREGATE_NO_INVARIANTS`](https://docs.proteanhq.com/dev/reference/fitness-functions/#aggregate-no-invariants)               | info    | Aggregate with no pre/post invariants.                                                                                                                                                                 |

### Bounded context

| Code                                                                                                                     | Level            | Flags                                                                                                                  |
| ------------------------------------------------------------------------------------------------------------------------ | ---------------- | ---------------------------------------------------------------------------------------------------------------------- |
| [`CIRCULAR_CLUSTER_DEPENDENCY`](https://docs.proteanhq.com/dev/reference/fitness-functions/#circular-cluster-dependency) | warning          | Aggregate clusters that link to each other in a cycle, through fields of a shared identity type or `Reference` fields. |
| [`INFRA_IMPORT_IN_DOMAIN`](https://docs.proteanhq.com/dev/reference/fitness-functions/#infra-import-in-domain)           | warning (opt-in) | Domain element importing from `protean.adapters`.                                                                      |

### Handler completeness

| Code                                                                                                                                 | Level   | Flags                                                     |
| ------------------------------------------------------------------------------------------------------------------------------------ | ------- | --------------------------------------------------------- |
| [`UNHANDLED_EVENT`](https://docs.proteanhq.com/dev/reference/fitness-functions/#unhandled-event)                                     | warning | Event with no registered consumer.                        |
| [`UNUSED_COMMAND`](https://docs.proteanhq.com/dev/reference/fitness-functions/#unused-command)                                       | warning | Command with no handler.                                  |
| [`ES_EVENT_MISSING_APPLY`](https://docs.proteanhq.com/dev/reference/fitness-functions/#es-event-missing-apply)                       | warning | Event-sourced event with no `@apply` handler.             |
| [`PUBLISHED_NO_EXTERNAL_BROKER`](https://docs.proteanhq.com/dev/reference/fitness-functions/#published-no-external-broker)           | warning | `published=True` event but no external broker configured. |
| [`AGGREGATE_WITHOUT_COMMAND_HANDLER`](https://docs.proteanhq.com/dev/reference/fitness-functions/#aggregate-without-command-handler) | warning | Aggregate with no write path.                             |
| [`PROJECTION_WITHOUT_PROJECTOR`](https://docs.proteanhq.com/dev/reference/fitness-functions/#projection-without-projector)           | warning | Projection that nothing populates.                        |
| [`QUERY_HANDLER_WITHOUT_QUERY`](https://docs.proteanhq.com/dev/reference/fitness-functions/#query-handler-without-query)             | warning | Query handler with no query registered.                   |
| [`PROJECTOR_HANDLES_ORPHANED_EVENT`](https://docs.proteanhq.com/dev/reference/fitness-functions/#projector-handles-orphaned-event)   | warning | Projector handling an unregistered event.                 |
| [`COMMAND_HANDLER_CROSS_CLUSTER`](https://docs.proteanhq.com/dev/reference/fitness-functions/#command-handler-cross-cluster)         | warning | Command handler for another cluster's command.            |
| [`EVENT_HANDLER_FOREIGN_EVENT`](https://docs.proteanhq.com/dev/reference/fitness-functions/#event-handler-foreign-event)             | warning | Event handler reacting to another cluster's event.        |
| [`SUBSCRIBER_NO_STREAMS`](https://docs.proteanhq.com/dev/reference/fitness-functions/#subscriber-no-streams)                         | info    | Subscriber with no stream configured.                     |
| [`PROCESS_MANAGER_UNCLOSED`](https://docs.proteanhq.com/dev/reference/fitness-functions/#process-manager-unclosed)                   | info    | Process manager with no `end=True` handler.               |

### Naming conventions

| Code                                                                                                           | Level | Flags                                          |
| -------------------------------------------------------------------------------------------------------------- | ----- | ---------------------------------------------- |
| [`EVENT_NOT_PAST_TENSE`](https://docs.proteanhq.com/dev/reference/fitness-functions/#event-not-past-tense)     | info  | Event name is not past tense.                  |
| [`COMMAND_NOT_IMPERATIVE`](https://docs.proteanhq.com/dev/reference/fitness-functions/#command-not-imperative) | info  | Command name is not verb-first imperative.     |
| [`AGGREGATE_NOT_NOUN`](https://docs.proteanhq.com/dev/reference/fitness-functions/#aggregate-not-noun)         | info  | Aggregate name reads as a process, not a noun. |

### Persistence, versioning, and deprecation

| Code                                                                                                                                     | Level   | Flags                                                                                                                                                                 |
| ---------------------------------------------------------------------------------------------------------------------------------------- | ------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [`ES_APPEND_MIXED_WITH_DATABASE_WRITE`](https://docs.proteanhq.com/dev/reference/fitness-functions/#es-append-mixed-with-database-write) | error   | One Unit of Work appends an event-sourced aggregate and writes to a database. The Unit of Work refuses the commit when the event store commits on its own connection. |
| [`UNBOUNDED_INDEXED_STRING`](https://docs.proteanhq.com/dev/reference/fitness-functions/#unbounded-indexed-string)                       | warning | An index over an unbounded string or `bytes` field.                                                                                                                   |
| [`UPCASTER_GAP`](https://docs.proteanhq.com/dev/reference/fitness-functions/#upcaster-gap)                                               | warning | Stored event version with no upcaster path.                                                                                                                           |
| [`DEPRECATED_ELEMENT`](https://docs.proteanhq.com/dev/reference/fitness-functions/#deprecated-element)                                   | info    | Element scheduled for removal.                                                                                                                                        |
| [`DEPRECATED_FIELD`](https://docs.proteanhq.com/dev/reference/fitness-functions/#deprecated-field)                                       | info    | Field scheduled for removal.                                                                                                                                          |

______________________________________________________________________

## The suppression system

Real domains adopt these checks gradually. Protean gives you two suppression layers, applied in this order.

### Element-level: `suppress_checks`

Silence specific codes for a single element with the `suppress_checks` class keyword. This is the right tool when a violation is a deliberate, documented exception for that element:

```
from protean import Aggregate, Domain, Index
from protean.fields import Text

domain = Domain(name="Notes")


class Note(
    Aggregate,
    indexes=[Index("body")],
    suppress_checks=["UNBOUNDED_INDEXED_STRING"],
):
    body = Text()
```

`suppress_checks` accepts a list of rule codes (a bare string is treated as a single code). Every element base except `Upcaster` takes it as a class keyword.

### Config-level: `[lint].suppressions`

For gradual remediation across the whole domain, the `[lint].suppressions` allow-list *grandfathers* the first `N` findings of a code. You adopt a rule without failing CI on pre-existing violations, while any *new* violation beyond `N` still surfaces:

```
[lint.suppressions]
UNHANDLED_EVENT = 3          # grandfather the first 3 findings; a 4th fails CI
```

Findings are sorted into a deterministic `(code, element, field, message)` order before the first `N` are dropped, so the same domain always suppresses the same findings.

### Which layer to use

| You want to…                                                      | Use                                                            |
| ----------------------------------------------------------------- | -------------------------------------------------------------- |
| Permanently exempt one element for a documented reason            | `suppress_checks` on that element                              |
| Adopt a rule on a legacy domain without fixing everything at once | `[lint].suppressions` allow-list, then drive the count to zero |

Per-element `suppress_checks` takes precedence over the config allow-list.

There is no global disable

Protean has no `disabled_rules` config key and no `--save-baseline` flag. The two layers above are the supported way to silence findings. For gradual adoption, the allow-list does the job a baseline would otherwise do. Two `info` rules are threshold-tunable (`[lint].aggregate_size_limit`, `[lint].handler_breadth_limit`) and `INFRA_IMPORT_IN_DOMAIN` is opt-in (`[lint].check_infra_imports`). `COMMAND_NOT_IMPERATIVE` accepts your project's own verbs when you list them in `[lint].command_verbs`.

______________________________________________________________________

## Strictness and CI gating

Two independent settings control severity, and each does a different job:

- **`--level`** (CLI, default `info`) filters what is *displayed*. It never changes the exit code and never filters the machine formats.
- **`[lint].level`** (config, default `warn`) is the *severity floor* that decides the exit code. This is what gates CI.

```
[lint]
level = "warn"        # errors + warnings gate CI (default)
```

| `[lint].level`   | Exit `0` unless…                                     |
| ---------------- | ---------------------------------------------------- |
| `error`          | there is a validator error or an `error` diagnostic. |
| `warn` (default) | there is an error or a warning.                      |
| `info`           | there is an error, warning, or info finding.         |

Exit codes: `1` on any validator error or `error` diagnostic (always) and on any finding at or above the floor, `2` on a malformed `[lint]` table, `0` otherwise. Set `level = "error"` while you burn down warnings, then tighten to `warn` once the domain is clean.

______________________________________________________________________

## CI integration

`protean check` can write its findings in two machine-readable formats. Both emit the **unfiltered** set of findings regardless of `--level`.

### SARIF → GitHub Code Scanning

`--format=sarif` emits [SARIF 2.1.0](https://sarifweb.azurewebsites.net/), which GitHub Code Scanning renders as inline PR annotations and a security dashboard:

```
# .github/workflows/fitness.yml
name: Architecture fitness
on: [push, pull_request]
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: pip install protean
      - run: protean check --domain=my_app.domain --format=sarif > protean.sarif
        continue-on-error: true      # upload even when findings gate the build
      - uses: github/codeql-action/upload-sarif@v3
        with:
          sarif_file: protean.sarif
```

Each SARIF result carries the rule's rationale and fix, and a `helpUri` back to this documentation.

### GitHub Actions annotations

For a simpler pipeline without Code Scanning, `--format=github-annotations` emits `::error`/`::warning`/`::notice` workflow commands that appear inline on the run:

```
      - run: protean check --domain=my_app.domain --format=github-annotations
```

______________________________________________________________________

## Writing custom rules

Register additional rules with the `[lint].rules` config key, a list of dotted import paths to callables with the signature `(ir: dict) -> list[dict]`:

```
[lint]
rules = ["my_app.lint.check_naming"]
```

```
# my_app/lint.py
def check_naming(ir: dict) -> list[dict]:
    """Flag aggregates whose short name is not PascalCase."""
    findings = []
    # ir["elements"] is a flat index of element type -> list of FQNs.
    for fqn in ir.get("elements", {}).get("AGGREGATE", []):
        name = fqn.rsplit(".", 1)[-1]
        if not (name[:1].isupper() and name.isalnum()):
            findings.append(
                {
                    "code": "AGGREGATE_NOT_PASCAL_CASE",
                    "element": fqn,
                    "level": "info",
                    "message": f"{name} should be PascalCase",
                }
            )
    return findings
```

The `ir` argument is the full IR document, see the [IR specification](https://docs.proteanhq.com/dev/reference/ir-specification/index.md) for its structure. Protean [resolves the shared types](https://docs.proteanhq.com/dev/reference/ir-specification/#resolving-a-field) before it calls the rule, so each field carries its full type and options. Do not call `resolve_shared_types()` in a rule. A custom finding requires `code`, `element`, `level` (`warning` or `info`), and `message`; `category` defaults to `custom`, and `rule`/`suggestion` are optional. A rule that raises, returns a non-list, or returns a finding missing a required key is logged and skipped. It never crashes `protean check`. Custom findings pass through the same suppression and gating machinery as built-in rules.

______________________________________________________________________

## Pre-commit integration

Run `protean check` locally on every commit alongside the [IR compatibility hooks](https://docs.proteanhq.com/dev/guides/compatibility-checking/#step-3-add-pre-commit-hooks). The [compatibility-checking guide](https://docs.proteanhq.com/dev/guides/compatibility-checking/index.md) shows how to set up the pre-commit hook. Point the hook at `protean check` to fail commits that introduce new violations.

______________________________________________________________________

## Related

- [Fitness Function Catalog](https://docs.proteanhq.com/dev/reference/fitness-functions/index.md): Every rule in detail.
- [`protean check` reference](https://docs.proteanhq.com/dev/reference/cli/check/index.md): Flags, formats, exit codes, JSON schema.
- [`[lint]` configuration](https://docs.proteanhq.com/dev/reference/configuration/#lint), config keys.
- [Compatibility checking](https://docs.proteanhq.com/dev/guides/compatibility-checking/index.md): The complementary IR-diff breaking-change checks.
