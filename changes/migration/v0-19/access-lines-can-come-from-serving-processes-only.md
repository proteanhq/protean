---
table: server
order: 420
---
**Access lines can come from serving processes only**

Nothing changes in 0.19 until you set the new `scope` key under [`[logging.access]`](../../reference/logging.md#loggingaccess).
A later release warns when `scope` is unset.
A release after that one changes the default from `"always"` to `"server"`.

---fix---

Set `scope = "server"` to adopt the coming default now.
Set `scope = "always"` to keep the lines in every process after the default changes.
