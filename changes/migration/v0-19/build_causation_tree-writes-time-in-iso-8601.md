---
table: persistence
order: 440
---
**`build_causation_tree` writes `time` in ISO 8601**

When a row's `time` is a `datetime`, `CausationNode.time` reads `2026-04-01T12:00:00+00:00` in place of `2026-04-01 12:00:00+00:00`.

---fix---

Update code that compares `time` with a hard-coded string.
`datetime.fromisoformat()` reads both forms.
