---
table: domain-model
order: 260
---
**`domain.init()` registers each class in the domain's folder**

`domain.init()` imports the modules at every depth of the domain's folder and registers each element class in them.
In 0.18, a class with no decorator and no `register()` call stayed unregistered.
Two domains on one folder, unregistered classes and test folders under the domain file can raise.
A base class in the folder registers as an element of its own.
A class that registered only because `init()` imported a folder it skips, such as a migrations folder, no longer registers.

---fix---

Give each domain its own folder, declare shared base classes with `abstract=True`, and register classes before `init()`.
Add `abstract=True` by hand to each existing `<Name>Base` class that `protean add` wrote to `aggregate_base.py`.
Move a module from a skipped folder into a folder that `init()` imports, or import it where the domain runs.
[Skipped folders](../../reference/domain-elements/element-bases.md#skipped-folders) lists the folders that `init()` skips.
