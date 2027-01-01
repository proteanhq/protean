---
table: domain-model
---
**`domain.init()` raises for a subfolder it cannot read**

`domain.init()` raises `PermissionError` when the process cannot list or search the domain folder, or a subfolder at any depth that `init()` does not skip.
A folder that the process can list and cannot search (mode 444) raises the error too. Python 3.14 and later give the same result as 3.12 and 3.13.
The error is also raised when the process cannot search a folder above the domain folder, and when a marker file such as `domain.toml` in a subfolder that `init()` does not skip is a link whose target the process cannot reach.
`domain.check()` raises the same errors.
In 0.18, `domain.init()` raised nothing for a mode 444 subfolder, or for an unreadable folder deeper than the first level. It also raised nothing for a mode 444 domain folder when `root_path` named the folder itself.

---fix---

Correct the permissions of the folder that the error names. For a link, correct the permissions on the path to its target.
If a subfolder holds no domain code, you can also move it out of the domain folder or start its name with `.`.
[Skipped folders](../../reference/domain-elements/element-bases.md#skipped-folders) lists the folders that `domain.init()` leaves out.
