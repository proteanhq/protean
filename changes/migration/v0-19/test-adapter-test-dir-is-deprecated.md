---
table: adapter-authors
order: 120
---
**`test-adapter --test-dir` is deprecated**

`protean test test-adapter --test-dir` emits `RemovedInProtean021Warning`.
It works for `--port database` until its removal in 0.21.0.

---fix---

Remove `--test-dir` and run the command from a Protean source checkout.
