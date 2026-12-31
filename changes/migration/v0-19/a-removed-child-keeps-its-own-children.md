---
table: domain-model
order: 180
---
**A removed child keeps its own children**

A child removed from a child list field, or a single child field set to `None`, keeps its own child fields.
A child moved to another field of its parent keeps its children in memory and in storage.

---fix---

Clear a removed child's fields in your own code where you expected them empty.
