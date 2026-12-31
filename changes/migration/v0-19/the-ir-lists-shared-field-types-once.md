---
table: ir-and-schemas
order: 280
---
**The IR lists shared field types once**

`protean ir check` reports a committed `.protean/ir.json` as stale, and the `protean-check-staleness` hook fails, when a field declared by annotation uses a name from a `type` statement, such as `type OrderId = str`.
Such a field names `OrderId` in `shared_type` or `content_shared_type`, and its entry no longer carries the `type`, `target` or options that `OrderId` supplies in `shared_type`.
`domain.to_ir()` raises `IncorrectUsageError` when two `type` statements with one module and name differ, or when a quoted type inside a shared type names different types in two elements.

---fix---

Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
In each tool that reads field entries from the IR, except a custom lint rule, call `resolve_shared_types()` from `protean.ir.shared_types` first ([Resolving a field](../../reference/ir-specification.md#resolving-a-field)).
A custom lint rule receives an IR that Protean has already resolved.
Rename one of two `type` statements that share a module and name.
Write a quoted type inside a shared type without quotes when it names different types.
See [Shared Types](../../reference/ir-specification.md#shared-types).
