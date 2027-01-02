---
table: adapter-authors
---
**A custom database adapter keeps records with an unset field in a negated filter**

A custom database adapter that follows SQL's `NULL` logic leaves out a record with an unset field in `exclude()` and `~Q`, and in an `update()` or `delete()` on such a query.
The conformance tests in `tests/conformance/database/test_negated_filters.py` fail for it.

---fix---

Inside a negation, at every depth, make a comparison false when its field or its `F` field is unset.
Add no check to `isnull` or to `exact` with `None`.
Leave `None` out of an `in` list, and count an unknown result of `any` as false.
[Write a database adapter](../write-an-adapter/database.md#what-does-the-adapter-implement) states the rule, and its [conformance suite](../write-an-adapter/database.md#run-the-conformance-suite) checks it.
