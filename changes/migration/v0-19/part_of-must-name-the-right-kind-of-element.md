---
table: domain-model
order: 590
---
**`part_of` must name the right kind of element**

An element whose `part_of` names the wrong kind of element raises `IncorrectUsageError` when it registers.
A `part_of` string that names the wrong kind makes `domain.init()` raise `ConfigurationError`, which reports the reference as unresolved.
A domain service is the exception: Protean checks only that its `part_of` has two or more entries.
An entity tied to an abstract aggregate raises `IncorrectUsageError` too.
An entity chain that loops back on itself makes `domain.init()` raise `ConfigurationError`.

---fix---

Point `part_of` at a kind of element the element accepts.
The `IncorrectUsageError` message names the kinds it accepts.
Check a `part_of` string against the same kinds.
See [Errors at class creation](../../reference/domain-elements/element-bases.md#errors-at-class-creation).
