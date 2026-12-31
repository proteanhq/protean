---
table: fields
order: 120
---
**Building an entity with a `timestamp()` field before `domain.init()` raises**

`protean upgrade` rewrites `DateTime(auto_now_add=True)` and `DateTime(auto_now=True)` as `timestamp()`.
Building an entity with a `timestamp()` field raises `IncorrectUsageError` before `domain.init()` when a `part_of` in its chain of parents names a class by string.
It also raises while a class in that chain is not registered.

---fix---

Call `domain.init()` before you build the entity, such as in a test fixture.
When a module that `domain.init()` imports builds the entity at module level, `domain.init()` itself raises the error.
Move that code into a function, and call the function after `domain.init()`.
See [`timestamp`](../../reference/fields/simple-fields.md#timestamp).
