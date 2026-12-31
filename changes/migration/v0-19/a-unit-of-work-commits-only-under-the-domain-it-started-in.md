---
table: persistence
order: 10
---
**A Unit of Work commits only under the domain it started in**

`commit()` and `rollback()` of a Unit of Work raise `TransactionError` while another domain's context is active.
A `with UnitOfWork():` block raises the same error when it ends inside another domain's context.

---fix---

Commit or roll back under the domain context the Unit of Work started in.
Run the other domain's work after the Unit of Work ends.
