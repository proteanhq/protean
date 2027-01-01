---
table: domain-model
---
**`domain.init()` raises for a subfolder it cannot read**

`domain.init()` raises `PermissionError` for a subfolder, at any depth, that the process cannot list or search.
On every supported Python version, 3.14 and later included, this covers a subfolder that the process can list and cannot search (mode 444).
In 0.18, `domain.init()` loaded no module from a mode 444 subfolder and raised nothing.
It also raised nothing for an unreadable folder deeper than the first level, because it did not read those folders.

---fix---

Correct the permissions of the subfolder, move it out of the domain folder, or start its name with `.`.
[Skipped folders](../../reference/domain-elements/element-bases.md#skipped-folders) lists the folders that `domain.init()` leaves out.
