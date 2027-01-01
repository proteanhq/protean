---
table: domain-model
---
**`domain.init()` raises for a subfolder it cannot read**

`domain.init()` raises `PermissionError` when the process cannot list or search the domain folder, or a subfolder at any depth that `init()` does not skip.
This includes a folder that the process can list and cannot search (mode 444), on Python 3.14 and later as on 3.12 and 3.13.
In 0.18, `domain.init()` raised nothing for a mode 444 folder, or for an unreadable folder deeper than the first level.

---fix---

Correct the permissions of the folder.
If a subfolder holds no domain code, you can also move it out of the domain folder or start its name with `.`.
[Skipped folders](../../reference/domain-elements/element-bases.md#skipped-folders) lists the folders that `domain.init()` leaves out.
