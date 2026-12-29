<!-- If this PR resolves an issue, put "Closes #<number>" on the first line. -->

## Summary

<!-- What does this change do, and why? If AI tooling helped, you are still the
author: you must understand the change and be able to explain every part of it. -->

## Checklist

- [ ] Tests added or updated, and the suite passes (`protean test`, plus `protean test -c PR --no-core -a <leg>` for each leg in `tests/adapters.toml` whose `paths` the change touches. For a change to a field type or to a `[triggers] all` path in that file, `protean test -c FULL` instead.)
- [ ] `ruff check` and `ruff format --check` are clean
- [ ] Changelog fragment added under `changes/` as `<issue>.<category>.md`
- [ ] Docs updated for any user-facing change (or N/A)
- [ ] Breaking changes carry a deprecation path or, before 1.0, a migration-guide entry as ADR-0004 Section 6 allows (see CONTRIBUTING.md and ADR-0004)
