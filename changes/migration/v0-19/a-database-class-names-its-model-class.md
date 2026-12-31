---
table: persistence
order: 690
---
**A database class names its model class**

`databases.get()` raises `ConfigurationError` for a database class that sets no `database_model_class`, and the domain cannot use it.
A class that subclasses a built-in database class inherits the attribute.

---fix---

Set `database_model_class` to the model class of the adapter, such as `MemoryModel` for a class that delegates to `MemoryDatabase`.
