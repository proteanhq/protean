---
table: adapter-authors
order: 110
---
**`test-adapter` marker names in `--capabilities` are deprecated**

`protean test test-adapter --capabilities` with a marker name such as `basic_storage` emits `RemovedInProtean021Warning`.
An unknown name exits 1, and a run where no report row collects a test exits 1.

---fix---

Pass the port's flag names.
`basic_storage` becomes `--capabilities CRUD,FILTER,BULK_OPERATIONS,ORDERING`.
