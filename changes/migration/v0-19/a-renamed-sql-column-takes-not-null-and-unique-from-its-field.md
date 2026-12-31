---
table: persistence
order: 740
---
**A renamed SQL column takes NOT NULL and UNIQUE from its field**

On a SQLAlchemy model, `name = sa.Column("full_name", sa.String(50))` [takes NOT NULL and UNIQUE](../../reference/domain-elements/element-bases.md#renamed-columns) from the field `name`, unless the column states `nullable` or `unique`.
In 0.18, the column accepted NULL and duplicates.
An existing table keeps its constraints until you migrate it.

---fix---

To keep the 0.18 column, declare `name = sa.Column("full_name", sa.String(50), nullable=True, unique=False)`.
To take the constraints, first fill the NULL values and remove the duplicates in the column.
Then, on a database under schema migrations, run `protean db migrate`, review the migration it generates, and run `protean db upgrade`.
On any other database, add the constraints with your own SQL.
