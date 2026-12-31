---
table: domain-model
order: 240
---
**Abstract events and commands cannot be created**

Creating an event or command declared with `abstract=True` raises `NotSupportedError`.
Reading a stored event of a class with `abstract=True` and `part_of` raises `DeserializationError`, and an event-sourced aggregate with one in its stream fails to load.

---fix---

Declare a concrete subclass that belongs to an aggregate, and create that.
To keep stored events readable, remove `abstract=True` from a class that has `part_of`.
See [`abstract`](../../reference/domain-elements/object-model.md#abstract).
