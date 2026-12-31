---
table: adapter-authors
order: 90
---
**The plugin's `--db` options are deprecated**

The plugin's `--db`, `--db-provider`, `--db-uri` and `--db-extra` options are deprecated and are removed in 0.21.0.

---fix---

Use `--adapter <name>` for `--db` and `--db-provider`, and `--adapter-config '<json>'` for `--db-uri` and `--db-extra`.
`--db MARIADB` becomes `--adapter mysql` with a MariaDB URI.
