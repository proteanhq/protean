---
table: persistence
order: 230
---
**A provider's `get_dao()` is now `dao_for()`**

Calling `get_dao()` on a provider raises `AttributeError`.
The repository calls `dao_for(entity_cls, model_cls)`.

---fix---

Rename a custom provider's `get_dao` to `dao_for` and its second argument to `model_cls`.
Call `dao_for()` where code called `get_dao()`.
