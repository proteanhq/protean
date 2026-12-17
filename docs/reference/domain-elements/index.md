# Domain Elements

Reference documentation for the core properties shared by all Protean domain
elements, the element bases, the object model, and identity configuration.

For guides on defining domain elements, see
[Model Your Domain](../../guides/domain-definition/index.md).

- [**Domain Constructor**](./domain-constructor.md): `Domain()` parameters: `root_path`, `name`, `config`, `identity_function`.
- [**Element bases**](./element-bases.md): The base of each element kind and its class keywords.
- [**Object Model**](./object-model.md): Meta attributes available on every domain element.
- [**Identity**](./identity.md): Identity strategies, types, and custom identity functions.
- [**Indexes**](./indexes.md): `Index` declarations on aggregates, entities and projections, options, dialect support, and `Index.from_sql` on database models for dialect-specific DDL that the portable `Index` API cannot model.
