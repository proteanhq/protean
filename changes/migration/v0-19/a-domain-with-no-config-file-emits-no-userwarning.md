---
table: testing
order: 30
---
**A domain with no config file emits no `UserWarning`**

A test that wraps the creation of such a domain in `pytest.warns(UserWarning)` fails.

---fix---

Remove the assertion, or check for the `DEBUG` record that `domain.init()` writes.
See [the configuration reference](../../reference/configuration/index.md#configuration-files).
