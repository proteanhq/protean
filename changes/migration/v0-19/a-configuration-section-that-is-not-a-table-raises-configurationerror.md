---
table: domain-model
order: 110
---
**A configuration section that is not a table raises `ConfigurationError`**

Loading the domain's configuration raises `ConfigurationError` when `tool` or `tool.protean` in `pyproject.toml`, or the section that `PROTEAN_ENV` names, holds a value that is not a table.
The message names the section.

---fix---

Write the section as a table, such as `[tool.protean]`, or point `PROTEAN_ENV` at a section that is a table.
