---
section: true
order: 370
checklist: migrate-data
---
## An `integer` identity is an `int`

Before 0.19, a domain with `identity_type = "integer"` kept text passed as the
added `id`. The schema that `protean schema generate` writes for that `id`
accepts only an integer.

The constructor now turns digit text into an `int`. It raises `ValidationError`
for any other value that is not an `int`:

```python
# fragment
Customer(id="42").id       # 42
Customer(id="legacy-1")
# ValidationError: {'id': ["'legacy-1' is not a valid integer"]}
```

The same rule covers the value an `identity_function` returns, the copy of the
`id` in a fact event, and the identifier passed to a repository's `get()`. In a
filter on the `id`, or on the link that a `Reference` adds for it, such as
`customer_id`, a lookup that compares values also converts digit text.
[Automatic identity field](../../reference/domain-elements/identity.md#automatic-identity-field)
states what each identity type accepts and which lookups convert.

Saving an object whose link holds digit text stores the `int`.

An identifier you declare, such as `ref: str = field(identifier=True,
max_length=50)`, is unchanged.

### Who is affected

- **Stored text ids**: A stored `id` such as `"legacy-1"` raises
  `ValidationError` when Protean loads its document, its event-sourced aggregate,
  its cached projection, or its row from a column that holds text. A custom
  database model can declare such a column. The column that Protean creates on a
  SQL provider is `INTEGER`, so its rows are unaffected. Reading a stored fact
  event that holds it raises `DeserializationError`. Digit text such as `"42"`
  loads as the `int` `42`.
- **Stored digit text with leading zeros**: `get("007")` now looks up `7`. It
  misses a cached projection, an Elasticsearch document or an event stream stored
  under `007`. `exists("007")` on a view returns `False` for that projection.
- **A custom database model that declares a text `id` column**: `get("42")` now
  compares the column with an `int`. PostgreSQL refuses the comparison, and
  `get()` raises `sqlalchemy.exc.ProgrammingError`. On SQLite, `get("007")`
  misses a row stored under `007`. Change the column to an integer type.
- **An `identity_function` that returns text**: Creating an object raises
  `ValidationError`, unless the text is digit text. Return an `int`.
- **Code that compares the `id` with digit text**: `customer.id == "42"` is now
  `False` for a customer created with `id="42"`. Compare with the `int`.
- **Code that uses the `id` as a dict key or in a set beside digit text**:
  Convert the text with `int(...)`, or the `id` with `str(...)`.
- **Code that passes the `id` to a field annotated `str`** on an event, a
  command or an aggregate: For a customer created with `id="42"`, that field now
  raises `ValidationError` ("Input should be a valid string"). Annotate the
  field `int`, or pass `str(customer.id)`.
- **Code that catches `ObjectNotFoundError` from `get()`**: `get("legacy-1")`
  and `get_or_none("legacy-1")` now raise `ValidationError`. Catch
  `ValidationError` as well, or check the text first. `get()` and `exists()` on
  a view raise it too.

### Correct the stored ids

Choose one of these. Stop the application before you change stored data, and
start it again after the last step. When you change a stored event, set its
checksum as
[A `float` or `int` field rejects a boolean](#float-and-integer-fields-reject-a-boolean)
shows.

#### Rewrite the ids as integers

Do these steps before you upgrade:

1. Choose an integer for each stored text `id`.
2. Write the integer to each row or document, and to each link that points to it.
   If a custom database model declares the `id` or the link as a text column,
   change the column to an integer type in the table and in the model.

    On Elasticsearch, Protean reads the `id` from the document's `_id`, which
    cannot change in place. For each document whose `_id` differs from the text
    of its integer, index the rewritten document under that text, such as `42`,
    and delete the document with the old `_id`.

3. For an event-sourced aggregate, rename the stream from
   `<category>-<old id>` to `<category>-<integer>`, and delete the snapshot.
4. For an aggregate with fact events, rename the stream from
   `<category>-fact-<old id>` to `<category>-fact-<integer>`.
5. In each renamed stream, set `metadata.headers.stream` to the new name.
6. In each stored event, replace the old id in every field that holds it. In a
   field annotated `str`, write the digits as text, such as `"42"`. In a field
   annotated `int`, write the integer.
7. In each stored fact event, write the integer to `id`, and to the `id` of each
   child entity in the payload.
8. Delete the cached entries of each cache-backed projection that has the added
   `id`, and rebuild the projection.

#### Keep text ids

Before you upgrade, back up the database and the event store. Then upgrade
Protean, and do these steps:

1. Set `identity_type = "string"`.
2. On the `function` strategy, `Domain.init()` refuses the added `id` with that
   type on a concrete aggregate, entity or database-backed projection. Declare
   the identifier on each of these that has the added `id`:

    ```python
    # fragment
    id: str = field(identifier=True, max_length=50, default_factory=next_id)
    ```

    `next_id` is your function that returns a new text id.

3. On a SQL provider, the column of `id` changes from `INTEGER` to `VARCHAR`.
   Convert that column and each link column. PostgreSQL, MySQL and MariaDB take
   the `ALTER` statements for `book` in
   [Convert the columns](#convert-the-columns). Write the field's `max_length` in
   place of `255`, and leave out the `UPDATE` statements, which rewrite UUID
   text. On SQL Server and SQLite, follow the steps below.
4. In each stored fact event, rewrite an integer `id` as text, and the `id` of
   each child entity in the payload. A declared `str` identifier refuses an
   `int`, so reading the event raises `DeserializationError` until you do.

On SQL Server, 0.18 created `id` as an `IDENTITY` column, which cannot change to
text. Convert a table such as `customer` in this order:

1. Find the names of the table's primary key and `UNIQUE` constraints in
   `sys.key_constraints`.
2. Copy the ids to a new column. Run the statements in a client that reads `GO`,
   such as `sqlcmd`. Leave out the two `UNIQUE` statements when `id` has no such
   constraint:

    ```sql
    ALTER TABLE customer DROP CONSTRAINT <primary_key_name>;
    ALTER TABLE customer DROP CONSTRAINT <unique_name>;
    ALTER TABLE customer ADD new_id VARCHAR(50);
    GO
    UPDATE customer SET new_id = CAST(id AS VARCHAR(50));
    ALTER TABLE customer ALTER COLUMN new_id VARCHAR(50) NOT NULL;
    ALTER TABLE customer DROP COLUMN id;
    GO
    EXEC sp_rename 'customer.new_id', 'id', 'COLUMN';
    GO
    ALTER TABLE customer ADD PRIMARY KEY (id);
    ALTER TABLE customer ADD UNIQUE (id);
    ```

3. Convert each link column in place, because it is not an `IDENTITY` column. SQL
   Server refuses to alter a column that an index uses, so drop such an index
   first and create it again after. For an `orders` table with the link
   `customer_id`:

    ```sql
    ALTER TABLE orders ALTER COLUMN customer_id VARCHAR(50) NULL;
    ```

On SQLite, rebuild a table such as `customer` in this order:

1. Drop each index you declared on the table, because an index keeps its name
   when the table is renamed. Then rename the table:

    ```sql
    DROP INDEX IF EXISTS ix_customer_name;
    ALTER TABLE customer RENAME TO customer_old;
    ```

2. Run `domain.setup_database()`, so Protean creates `customer` and its indexes.
3. Copy the rows, and drop the old table. Cast each link column the same way as
   `id`:

    ```sql
    INSERT INTO customer (id, name, _version)
        SELECT CAST(id AS TEXT), name, _version FROM customer_old;
    DROP TABLE customer_old;
    ```
