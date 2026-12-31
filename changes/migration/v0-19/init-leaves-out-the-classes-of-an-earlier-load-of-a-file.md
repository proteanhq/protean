---
table: domain-model
order: 540
---
**`init()` leaves out the classes of an earlier load of a file**

After a module of a domain is reloaded in one process, `init()` leaves out the earlier classes and emits a `RuntimeWarning`.
It raises `IncorrectUsageError` when the domain, or a module that was not reloaded, still refers to an earlier class or to the closed earlier domain.

---fix---

Close the domain, then reload each of its modules, the module that creates the domain included, or restart the process.
The [registration guide](../compose-a-domain/register-elements.md#reloading-a-domains-modules) shows the steps, and [Reloaded modules](../../reference/domain-elements/element-bases.md#reloaded-modules) lists each case that raises.
