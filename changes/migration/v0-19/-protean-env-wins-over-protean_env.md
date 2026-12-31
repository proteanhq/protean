---
table: testing
order: 10
---
**`--protean-env` wins over `PROTEAN_ENV`**

`pytest --protean-env memory` applies the `[memory]` overlay when the shell already sets `PROTEAN_ENV`.
In 0.18 the shell's value applied.

---fix---

To select the environment from the shell, remove `--protean-env` from `addopts`, `PYTEST_ADDOPTS` and the pytest command.
The [pytest plugin reference](../../reference/testing/pytest-plugin.md#cli-options) gives the order of precedence.
