# `protean verify`

Run a project's three health checks in order and return one verdict. `verify` composes the steps you would otherwise run by hand:

1. **Init**: Discover the domain and initialize it (`Domain.init`).
1. **Check**: Run the domain health validation (`Domain.check`), the same engine behind [`protean check`](https://docs.proteanhq.com/dev/reference/cli/check/index.md).
1. **Tests**: Run the project's own `pytest` suite in the project directory.

Running `verify` is the fastest way to confirm that a freshly scaffolded project works, and a single command to gate CI on.

```
# Verify the project discovered from the current directory
protean verify

# Explicit domain and project directory
protean verify --domain=my_app.domain --path=.

# Machine-readable envelope (CI-friendly)
protean verify --json

# Run all three stages under the memory environment
protean verify --env memory
```

## Options

| Option     | Short | Default | Description                                                                                                                                                                    |
| ---------- | ----- | ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `--domain` | `-d`  | `.`     | Path to the domain module (e.g. `my_app.domain`). Uses the same [domain discovery](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md) as other commands. |
| `--path`   |       | `.`     | Project directory to run the tests in. `pytest` is invoked here, so it is where your project's test discovery is rooted.                                                       |
| `--env`    |       | `test`  | The environment (`PROTEAN_ENV`) that init, check and tests all run under. Must not be blank; surrounding spaces are removed.                                                   |
| `--json`   |       | `false` | Emit a JSON envelope on stdout instead of the human table.                                                                                                                     |

`verify` runs `pytest` in a child process using the same interpreter that runs Protean (`sys.executable -m pytest`). When the project directory has a `src/` folder (the src-layout a scaffolded project uses), `verify` puts that folder on the child's `PYTHONPATH`. The project's own tests can then import the package before it is installed.

All three stages run under the environment `--env` names. Before it imports the domain, `verify` sets `PROTEAN_ENV` to that value. Init and check then load the matching [config overlay](https://docs.proteanhq.com/dev/reference/configuration/#multiple-environments). `verify` also passes the same value to the `pytest` child. A `PROTEAN_ENV` exported in your shell does not change the config any stage loads. `verify` removes `PROTEAN_DEBUG` and `VIRTUAL_ENV` from the child's environment. The shell's value still picks the default log level and format, because `verify` sets up logging before the stages run. The child's `PROTEAN_ENV` also takes precedence over a `--protean-env` option in the project's pytest `addopts` or in `PYTEST_ADDOPTS`. Project test code that sets `PROTEAN_ENV` itself, such as a `conftest.py` or a pytest-env `env` setting, still changes the tests stage only.

## Exit codes

`verify` follows the [CLI-wide exit-code convention](https://docs.proteanhq.com/dev/reference/cli/conventions/index.md) and gives its stage classes codes above the shared `0`/`2`. The code is a stable contract, ordered by precedence (init before check before tests):

| Exit code | Meaning                                                                                      |
| --------- | -------------------------------------------------------------------------------------------- |
| `0`       | All green: init, check, and tests all pass.                                                  |
| `2`       | Usage error: the domain was not found, `--path` is not a directory, or `--env` is blank.     |
| `3`       | The domain was found but failed to initialize.                                               |
| `4`       | Check failed: a malformed `[lint]` config, or findings at or above the `[lint].level` floor. |
| `5`       | Tests failed.                                                                                |

A malformed command line (an unknown flag, a missing option value) is rejected by the argument parser **before** `verify` runs and also exits `2`. That is Click's convention, which the usage class here matches. The table above applies once `verify` itself starts running.

(These codes shifted up by one from an earlier unreleased set so that `2` is reserved for usage; see the [v0.18 migration note](https://docs.proteanhq.com/dev/reference/migration/v0-18/#check-and-verify-machine-output-changed-shape-and-exit-codes).)

The check stage honours `[lint].level` (default `"warn"`), the **same** severity floor [`protean check`](https://docs.proteanhq.com/dev/reference/cli/check/index.md) uses: `"error"` gates on errors only, `"warn"` also gates on warnings, `"info"` gates on any finding. A malformed `[lint]` block (a bad `suppressions` count, a non-table `[lint]`, an invalid `level`) gates as a check failure too. `verify` validates the `[lint]` block the way `check` does. Check and tests both run even when check fails. The `--json` envelope therefore carries every stage's result. The exit code follows the precedence above.

An empty test directory (`pytest` collects nothing and returns `5`) is treated as a **pass** for the tests stage. The returncode is preserved in the envelope so "no tests" is distinguishable from "tests passed".

## JSON envelope

`--json` prints a single [result envelope](https://docs.proteanhq.com/dev/reference/cli/conventions/#the-result-envelope) on stdout: a coarse `status`, the verdict and stage tree under `data`, and the check-stage diagnostics at the top level.

```
{
  "version": "0.1.0",
  "status": "pass",
  "data": {
    "verdict": "pass",
    "stages": {
      "init": { "status": "pass", "error": null },
      "check": {
        "status": "pass",
        "counts": { "errors": 0, "warnings": 0, "infos": 0 },
        "errors": [],
        "diagnostics": []
      },
      "tests": { "status": "pass", "returncode": 0, "passed": 12, "failed": 0 }
    }
  },
  "diagnostics": []
}
```

| Field                     | Description                                                                                                                                                                                                                                                  |
| ------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `status`                  | Coarse verdict: `pass` (exit 0), `fail` (a failed stage), or `error` (a usage error, exit 2).                                                                                                                                                                |
| `data.verdict`            | `pass` only when every stage passes; otherwise `fail`.                                                                                                                                                                                                       |
| `data.stages.init.status` | `pass` or `fail` once init runs; `skipped` (with no other sub-keys) if `verify` aborts before init, for example when `--path` is not a directory.                                                                                                            |
| `data.stages.check`       | The `status` plus the `counts`, `errors`, and `diagnostics` from `Domain.check()` (see the [check envelope](https://docs.proteanhq.com/dev/reference/cli/check/#result-envelope)). A malformed `[lint]` config is reported here as a single synthetic error. |
| `data.stages.tests`       | The `status`, the pytest `returncode`, and best-effort `passed`/`failed` counts parsed from pytest's summary line. The returncode, not the parsed counts, decides pass/fail.                                                                                 |
| `data.error`              | Present only for a usage error caught before any stage ran, for example when `--path` is not a directory or `--env` is blank. It carries the same human-facing message that goes to stderr in the non-`--json` case.                                         |
| `diagnostics`             | The check-stage diagnostics, surfaced at the top level (empty when check never ran).                                                                                                                                                                         |

`verify` aborts early when the domain is not found (exit 2), `--path` is not a directory (exit 2), `--env` is blank (exit 2), or init fails (exit 3). In each case, `verify` reports the stages that never ran as a bare `{ "status": "skipped" }` **without** their other sub-keys. A consumer that reads, say, `data.stages.check.counts` must guard for the skipped shape (or check the top-level `status`/`data.verdict` first). The domain-not-found and init-failure cases carry their message under `data.stages.init.error` instead of `data.error`, since those are tied to the init stage.

## Related

- [`protean check`](https://docs.proteanhq.com/dev/reference/cli/check/index.md): The domain validation step, run on its own.
- [`protean new`](https://docs.proteanhq.com/dev/reference/cli/project/new/index.md): Scaffold a project, then `protean verify` it.
