---
table: domain-model
order: 280
---
**One type string names one class in a domain**

`register_external_event()` or `domain.init()` raises `IncorrectUsageError` when a domain maps an external event under a type string that already names another class.
It also raises for any version of the type string of an event or command of the domain.
In 0.18 the class written last took the string with no error, so a message loaded as that class and a handler of the other class received it.

---fix---

Map an external event under a type string whose domain and class name match no event or command of your domain.
[Type strings](../../reference/domain-elements/element-bases.md#type-strings) lists the strings that clash.
