---
table: testing
order: 20
---
**A domain imported in `conftest.py` applies the test overlay**

When the shell sets no `PROTEAN_ENV`, a domain that `conftest.py` imports at module level applies the `[test]` overlay, or the one `--protean-env` names, where 0.18 used the base configuration.
`os.environ.setdefault("PROTEAN_ENV", ...)` in a `conftest.py` has no effect.

---fix---

Check that the `[test]` overlay names the adapters the tests need.
In `conftest.py`, assign `os.environ["PROTEAN_ENV"]` before the domain import, or set `addopts = --protean-env=<name>`.
See the [pytest plugin reference](../../reference/testing/pytest-plugin.md#cli-options).
