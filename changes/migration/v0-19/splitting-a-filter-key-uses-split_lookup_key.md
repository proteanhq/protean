---
table: adapter-authors
order: 200
---
**Splitting a filter key uses `split_lookup_key()`**

`BaseProvider._extract_lookup(key)` is gone.

---fix---

Call `split_lookup_key(key)` from `protean.utils.query` to get the stored name and the lookup name (`"exact"` for a key without `__`).
The lookup is the text after the last `__`.
Pass the name to the adapter's `get_lookup()` to get the class.
