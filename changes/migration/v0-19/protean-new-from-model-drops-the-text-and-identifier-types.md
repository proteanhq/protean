---
table: cli
order: 250
---
**`protean new --from-model` drops the `text` and `identifier` types**

A model file that declares a field as `text` or `identifier` makes `protean new --from-model` fail with an error that names the replacement.
In `protean.scaffold`, `emit_model` raises `ModelEmitError` on an IR field of kind `text` or `identifier`, and `generate_slice_plan` raises `SliceGeneratorError` on a field of type `Text` or `Identifier`.

---fix---

Write `string` in place of `text` and `identifier`.
Write `string(key)` for the key field of a projection ([Building from a model](../../reference/cli/project/new.md#building-from-a-model)).
