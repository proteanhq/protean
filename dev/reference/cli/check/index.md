# `protean check`

Validate a Protean domain and report errors, warnings, and diagnostics. Unlike `protean server` or `protean shell`, `check` does **not** initialize adapters. It resolves references, wires handlers, runs every validation check, and builds the IR (the intermediate representation of the domain) to collect [architecture fitness function](https://docs.proteanhq.com/dev/reference/fitness-functions/index.md) diagnostics. It is designed to run in CI and pre-commit hooks.

```
# Check the domain discovered from the current directory
protean check

# Check an explicit domain module
protean check --domain=my_app.domain

# Emit machine-readable output
protean check --format=json
protean check --format=sarif > protean.sarif
```

When `--domain` names a file, `check` imports it and walks the directory that holds it, the same way `Domain.init()` does. A domain declared as `Domain(__name__)` has a module name as its root path, which names no directory. `check` then checks the domain without walking any directory and logs a warning. If another module in the domain file's directory raises an error on import, `check` exits `2` and prints one line that names the `--domain` value and the error.

If the IR cannot be built, `check` reports the failure as one error, with `element` set to `to_ir` and the exception class name as its `code`, and exits `1`.

## Options

| Option     | Short | Default | Description                                                                                                                                                                                                                       |
| ---------- | ----- | ------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--domain` | `-d`  | `.`     | Path to the domain module (e.g. `my_app.domain`). Uses the same [domain discovery](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md) as other commands.                                                    |
| `--format` | `-f`  | `rich`  | Output format: `rich`, `json`, `sarif`, or `github-annotations`.                                                                                                                                                                  |
| `--level`  | `-l`  | `info`  | Minimum severity to **display**: `error`, `warning`, or `info`. Filters the `rich`/`--quiet` human output only. It never changes the exit code, and it never filters the machine formats (`json`, `sarif`, `github-annotations`). |
| `--quiet`  | `-q`  | `false` | Show only a one-line count summary and set the exit code.                                                                                                                                                                         |

## Output formats

| Format               | Description                                                                  |
| -------------------- | ---------------------------------------------------------------------------- |
| `rich`               | Human-readable table (default).                                              |
| `json`               | The shared CLI [result envelope](#result-envelope), `indent=2`, keys sorted. |
| `sarif`              | [SARIF 2.1.0](https://sarifweb.azurewebsites.net/) for GitHub Code Scanning. |
| `github-annotations` | GitHub Actions `::error`/`::warning`/`::notice` workflow commands.           |

The `json`, `sarif`, and `github-annotations` formats always emit the **unfiltered** set of findings regardless of `--level`, because they feed machines (an agent consuming the envelope, a Code Scanning upload, CI annotations). A display filter must not silently drop findings that a machine reads. So a `json` envelope with `status="fail"` always carries the diagnostics and counts that caused it. Filter with `jq` if you want a subset.

## Exit codes

`check` follows the [CLI-wide exit-code convention](https://docs.proteanhq.com/dev/reference/cli/conventions/index.md). The code is driven by the **unfiltered** counts and gated by the `[lint].level` config key (the severity *floor*), not by the `--level` display flag:

| Exit code | Meaning                                                                                                                                                                        |
| --------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `0`       | Nothing at or above the configured floor.                                                                                                                                      |
| `1`       | A findings failure: validator errors, an IR-build error, an `error` diagnostic, or a warning/info at or above the floor. The severity detail is in the envelope, not the code. |
| `2`       | A usage or environment error: a bad `--domain`, `--level`, or `--format`; a domain that will not load; or a malformed `[lint]` config.                                         |

The single findings-failure code (`1`) replaced an earlier split (errors `1`, warnings `2`). The envelope now carries the severity. Load and config errors, previously `1`, are usage errors (`2`).

`[lint].level` maps as follows (default `warn`):

| `[lint].level`   | Gates on                                                                                     |
| ---------------- | -------------------------------------------------------------------------------------------- |
| `error`          | Errors only, validator errors and `error` diagnostics alike (warnings and infos never gate). |
| `warn` (default) | Errors and warnings.                                                                         |
| `info`           | Errors, warnings, and infos.                                                                 |

See the [`[lint]` configuration reference](https://docs.proteanhq.com/dev/reference/configuration/#lint) for the full set of config keys.

## Result envelope

The `--format=json` output is the shared CLI [result envelope](https://docs.proteanhq.com/dev/reference/cli/conventions/#the-result-envelope): a coarse `status`, the check report under `data`, and the diagnostics list at the top level.

```
{
  "version": "0.1.0",
  "status": "fail",
  "data": {
    "domain": "my_app",
    "status": "warn",
    "errors": [],
    "counts": { "errors": 0, "warnings": 1, "infos": 0 }
  },
  "diagnostics": [
    {
      "category": "aggregate_design",
      "code": "CROSS_AGGREGATE_REFERENCE",
      "element": "my_app.ordering.Order",
      "field": "customer",
      "level": "warning",
      "message": "Order.customer references another aggregate root",
      "rule": {
        "rationale": "Aggregates coordinate other aggregates by identity, not by object reference...",
        "fix": "Hold the other aggregate by its identifier instead of a Reference..."
      },
      "suggestion": "Hold the other aggregate by its identifier instead of a Reference..."
    }
  ]
}
```

**Envelope fields**

| Field         | Type   | Description                                                                                                           |
| ------------- | ------ | --------------------------------------------------------------------------------------------------------------------- |
| `version`     | str    | Envelope format version.                                                                                              |
| `status`      | str    | Coarse verdict: `pass` (exit 0), `fail` (a findings failure, exit 1), or `error` (a usage/environment error, exit 2). |
| `data`        | object | The check report (fields below).                                                                                      |
| `diagnostics` | list   | Fitness function findings (see below). Carried at the top level, not under `data`.                                    |

**`data` fields**

| Field    | Type   | Description                                                                                                                                                                                                                                                                                                               |
| -------- | ------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `domain` | str    | The domain name.                                                                                                                                                                                                                                                                                                          |
| `status` | str    | Fine-grained status: `pass`, `info`, `warn`, or `fail`.                                                                                                                                                                                                                                                                   |
| `errors` | list   | Fatal errors. Each has `code` and `message`. Holds validator errors when the domain is malformed, or one IR-build error (`element` `to_ir`, `level` `error`, the exception class name as `code`) when the domain is valid but its IR cannot be built. Empty when neither happens; when non-empty, `diagnostics` is empty. |
| `counts` | object | `{errors, warnings, infos}` tallies. `errors` counts the `errors` entries and the `error` diagnostics.                                                                                                                                                                                                                    |

On a usage/environment error (`status: "error"`, exit 2) `data` carries a single `error` message instead of the report, and `diagnostics` is empty.

**Diagnostic fields**

| Field             | Type   | Description                                                                                                                                                                                                                                      |
| ----------------- | ------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `category`        | str    | Rule category, one of `aggregate_design`, `bounded_context`, `handler_completeness`, `naming_conventions`, `persistence`, `versioning`, `deprecation`, or `custom`.                                                                              |
| `code`            | str    | The rule code (e.g. `CROSS_AGGREGATE_REFERENCE`). See the [catalog](https://docs.proteanhq.com/dev/reference/fitness-functions/index.md).                                                                                                        |
| `element`         | str    | Fully-qualified name of the offending element.                                                                                                                                                                                                   |
| `field`           | str    | The offending field, on field-scoped rules only.                                                                                                                                                                                                 |
| `level`           | str    | `error`, `warning` or `info`.                                                                                                                                                                                                                    |
| `message`         | str    | Human-readable description of this specific finding.                                                                                                                                                                                             |
| `rule`            | object | Rule metadata: `rationale` (why the rule exists) and `fix` (suggested remediation).                                                                                                                                                              |
| `suggestion`      | str    | Remediation text. Equals `rule.fix` unless the rule gives text for this finding.                                                                                                                                                                 |
| `teaching_skills` | list   | Names of the DX-pack skills that teach this code, sorted. Present only when a skill declares the code (under `metadata.diagnostic_codes` in its `SKILL.md`); omitted for a code no skill teaches, or when the pack is stripped from the install. |

## CI integration

Emit a SARIF document for GitHub Code Scanning, or inline annotations without it:

```
protean check --domain=my_app.domain --format=sarif > protean.sarif
protean check --domain=my_app.domain --format=github-annotations
```

See the [Architecture Fitness Functions guide](https://docs.proteanhq.com/dev/guides/architecture-fitness-functions/#ci-integration) for the full CI walkthrough: the GitHub Actions workflow, SARIF upload, and how to choose the gating floor.

## Related

- [Architecture Fitness Functions guide](https://docs.proteanhq.com/dev/guides/architecture-fitness-functions/index.md): Running, suppressing, and extending the checks.
- [Fitness Function Catalog](https://docs.proteanhq.com/dev/reference/fitness-functions/index.md): Every rule, its rationale, and its fix.
- [`[lint]` configuration](https://docs.proteanhq.com/dev/reference/configuration/#lint), config keys.
- [`protean upgrade`](https://docs.proteanhq.com/dev/reference/cli/upgrade/index.md): Rewrites old element forms, supported field functions and [child method calls](https://docs.proteanhq.com/dev/reference/cli/upgrade/#child-methods), writes [value object classes made from an entity](https://docs.proteanhq.com/dev/reference/cli/upgrade/#value-objects-made-from-an-entity), and moves [stored names, table names and SQL indexes](https://docs.proteanhq.com/dev/reference/cli/upgrade/#database-models) to database models. With `--check`, it writes no file and lists these forms, the [old forms it only reports](https://docs.proteanhq.com/dev/reference/cli/upgrade/#old-forms-the-command-only-reports) and the [behaviour findings](https://docs.proteanhq.com/dev/reference/cli/upgrade/#output). With `--domain`, it also lists what a domain needs before it moves to a newer Protean.
