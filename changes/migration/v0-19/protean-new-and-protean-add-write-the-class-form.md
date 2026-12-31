---
table: cli
order: 170
---
**`protean new` and `protean add` write the class form**

New slices use base classes, class keywords and an `identity.py` with the aggregate's identity type.
The aggregate has an identifier such as `example_id` and no `id`.
`generate_slice_plan()` called with three positional arguments, or with no `project_root`, raises `TypeError`.
`emit_model()` raises `ModelEmitError` for a slice that `protean add` writes, because its identity type and `auto()` identifier have no text form.
`protean add` exits `2` in a project with `identity_strategy = "function"` and `identity_type = "string"`.

---fix---

Drop the `domain_var` argument from `generate_slice_plan()` calls, and pass the project's folder as `project_root=`.
Remove `id` and `<slug>_id` from the aggregate in a `--from-model` file.
Where `protean add` refuses the identity settings, write the slice by hand and give the identifier a `max_length`.
See [what the slice generator refuses](../../reference/cli/project/add.md#what-the-slice-generator-refuses).
Rename an element that clashes with a name the generated module imports.
Run `protean upgrade` on files that earlier releases wrote, because [the element decorators are removed](#the-element-decorators-are-removed).
