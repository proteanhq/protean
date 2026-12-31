---
table: ir-and-schemas
order: 30
---
**The standalone `.proto` generators are deprecated**

`generate_proto_schemas()`, and `generate_proto_schema()` without `import_path`, emit `RemovedInProtean021Warning`.
Both raise `ValueError` when two copied classes share a name or a copied class has the element's name.

---fix---

Write the files with `write_schemas(domain.to_ir(), output_dir, fmt="protobuf")` or `protean schema generate --format protobuf`.
Rename one of two classes that share a name.
