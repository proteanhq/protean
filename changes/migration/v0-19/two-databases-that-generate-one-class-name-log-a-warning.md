---
table: persistence
---
**Two databases that generate one class name log a warning**

`domain.init()` logs a warning that names both databases when two managed databases, such as `my_db` and `MyDb`, give the same name to their generated outbox or `ProcessedMessage` classes.
In 0.18, it logged a "Replacing Element" warning that named only the generated class.

---fix---

Rename one of the databases in the configuration, and use the new name in each `database` option that refers to it.
The [logging reference](../../reference/logging.md#proteandomaininfrastructure) gives the cause of the warning.
