---
table: ir-and-schemas
order: 100
---
**New in `ir diff`: stored name and `None` changes are breaking**

When both IRs are v0.5.0 or later, `ir diff` reports a changed stored name as a breaking `stored_name_changed`.
It then also compares the attributes when a single value object field of a saved element gets another value object class.
It reports a lost attribute as a breaking `field_removed`, an added required attribute with no default as a breaking `required_field_added`, and an attribute of another type as a breaking `field_type_changed`.
When the newer IR is v0.5.0 or later, it reports a field that stops accepting `None` as a breaking `field_made_non_nullable` and, on a published event, `contract_field_made_non_nullable`.
An older left IR gives these two only for a field whose entry shows that it accepted `None`. 0.18 rated a rename with `renamed_from` as a safe `field_renamed`.
Under `strictness = "strict"`, it exits 1 and the `protean-check-compat` hook fails.

---fix---

Give the renamed field its old stored name in every [database model](../change-state/database-models.md#renaming-a-stored-column) of the element, or rename the column in a database migration.
Fill stored `None` values before you deploy a field that refuses them.
See [Stored names](../../reference/compatibility/index.md#stored-names), [Fields that accept `None`](../../reference/compatibility/index.md#fields-that-accept-none) and [Comparing with an older IR](../../reference/compatibility/index.md#comparing-with-an-older-ir).
