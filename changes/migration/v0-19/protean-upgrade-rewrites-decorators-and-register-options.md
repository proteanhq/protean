---
table: cli
order: 210
---
**`protean upgrade` rewrites decorators and `register()` options**

`protean upgrade <path>` rewrites a domain decorator as a base class, and moves the options of a decorator or a `register()` call to the class statement.
It deletes the `register()` calls that a domain's folder makes redundant.
It lists each form that it leaves unchanged.

---fix---

Read [what the rewrite changes](../../reference/cli/upgrade.md#what-the-rewrite-changes).
Change by hand each [form that the command leaves](../../reference/cli/upgrade.md#forms-the-rewrite-leaves-unchanged).
Restore the deleted `register()` calls of a domain when the command [does not trace](../../reference/cli/upgrade.md#where-each-class-gets-its-domain) its `init(traverse=False)` call.
