---
table: ir-and-schemas
order: 10
---
**Generated `.proto` files import each other**

`protoc` fails on a generated file when it cannot find the files that file imports.
`protean schema generate --format protobuf` writes each registered value object and entity to a file of its own, and generated code no longer holds a copy of the type in each file.
The command fails when two elements map to one file.

---fix---

Pass `-I <output>/schemas` to `protoc`.
Point generated code that used a copied type at the type's own full name, such as `shared.kernel.Money`.
Rename one of two classes that clash.
See [`protean schema generate`](../../reference/cli/schema.md#protean-schema-generate) for the types that a file still nests.
