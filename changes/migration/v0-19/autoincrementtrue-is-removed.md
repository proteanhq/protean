---
section: true
order: 140
checklist: migrate-data
---
## `Auto(increment=True)` is removed

No database assigns a field's value. An `Auto()` declaration from 0.18 raises
`IncorrectUsageError` when it holds `increment`, `increment=False` included, and
the error names the replacement. `Auto(True)` raises `TypeError`. The new
`auto()` takes no `increment`.

### Change the declaration

`protean upgrade --check` lists a field declared with `Auto(increment=True)` under
`INCREMENT_REMOVED`. The command leaves the declaration unchanged, so change it
by hand.

Write a function that returns the next number, and pass it as the
`default_factory`. The constructor calls the function when it gets no number. A
sequence number is a field on an aggregate with its own identifier:

```python
# fragment
# Before
class Invoice(Aggregate):
    invoice_number: Auto(increment=True)

# After
class Invoice(Aggregate):
    invoice_number: int = field(default_factory=next_invoice_number, unique=True)
```

An aggregate whose identifier is the number, and whose table has rows, can keep
that identifier:

```python
# fragment
# Before
class Ticket(Aggregate):
    number: Auto(identifier=True, increment=True)

# After
class Ticket(Aggregate):
    number: int = field(identifier=True, default_factory=next_ticket_number)
```

An event-sourced aggregate, its entities and a value object refuse
`unique=True`, so declare the field without it there. On an event-sourced
aggregate, the identifier can still be the number.
[An event-sourced aggregate cannot declare a unique field](#an-event-sourced-aggregate-cannot-declare-a-unique-field)
has the details.

`_create_new()` calls a function such as `next_invoice_number` only for the
identifier, and leaves any other number `None`. In the factory method of an
event-sourced aggregate, call the function yourself and put the number in the
creation event. Set the field from the event in the `@apply` handler.

The function must return a number higher than every stored one. Read the number
from a source every process shares, such as a database sequence.

The identifier holds its value from construction. Code that tested for a `None`
identifier to find an unsaved object tests `ticket._state.is_new` instead.

### Regenerate the IR and check published events

An IR that 0.18 wrote can hold `"increment": true` on a field. The schema
generators ignore the key. They wrote the field as an integer in 0.18, such as a
`long` in Avro, and write it as a string from 0.19. Regenerate the IR after you
change the declaration, so the generated schemas hold an integer.

On a published event, the change from `Auto` to an `int` annotation is a
breaking change. The IR comparison reports it as `contract_field_type_changed`.

### Who is affected

New tables need nothing. An existing table needs a step in these cases:

- **The `increment` field is the identifier**: Run the statement for your
  database in the next section. SQLite holds a plain `INTEGER` primary key and
  needs no step.
- **The `increment` field is not the identifier**: The column is a plain
  `INTEGER` on every database and needs no step. No SQL database assigned it a
  number, so its rows can hold `NULL`, and a row with `NULL` raises
  `ValidationError` on load under an `int` annotation. Give each of those rows
  a number, or annotate the field `int | None`. A new `unique=True` also needs
  a unique constraint on the column.
- **A custom database model declares an auto-increment key**: The database
  still numbers the row, and Protean no longer copies the number to the object.
  An identifier declared with `default=None` stays `None` after the save. When
  you change a field of that object and `add()` it again, Protean raises
  `ObjectNotFoundError`. Give the identifier
  a `default_factory`, and set `autoincrement=False` on the model's column. Then
  run the statement for your database in the next section.
- **Another table links to the identifier, on a `string` domain**: Convert the
  `VARCHAR` link column to `INTEGER`, as `invoice` in
  [Convert the columns](#convert-the-columns).
- **Another table links to the identifier, on a `uuid` domain**: A save with a
  link value failed, so the column holds only `NULL`. Drop the column and add it
  back as a nullable `INTEGER` column.

### Stop the database from assigning the identifier

In these examples, `ticket` has the identifier `number` and the columns `title`
and `_version`. On a database under schema migrations, write the statements into
a migration by hand with `op.execute()`, and run `protean db upgrade`.

PostgreSQL made the column `SERIAL`. Drop its default:

```sql
ALTER TABLE ticket ALTER COLUMN number DROP DEFAULT;
```

The sequence `ticket_number_seq` stays, and your function can read it with
`SELECT nextval('ticket_number_seq')`. A row saved with a number from your code
did not advance the sequence. Move the sequence to the highest stored number
before the first read:

```sql
SELECT setval('ticket_number_seq', (SELECT MAX(number) FROM ticket));
```

MySQL and MariaDB made the column `AUTO_INCREMENT`. Modify the column without
it:

```sql
ALTER TABLE ticket MODIFY number INTEGER NOT NULL;
```

SQL Server made the column `IDENTITY`, refuses a value the domain supplies for
it, and cannot remove `IDENTITY` with `ALTER COLUMN`. Copy the rows into a table
without it:

1. Rename the old table:

    ```sql
    EXEC sp_rename 'ticket', 'ticket_old';
    ```

2. Run `domain.setup_database()`, so Protean creates `ticket`. In a migration,
   write the `CREATE TABLE` statement instead.
3. Copy the rows, and drop the old table:

    ```sql
    INSERT INTO ticket (number, title, _version)
        SELECT number, title, _version FROM ticket_old;
    DROP TABLE ticket_old;
    ```

Protean creates no foreign keys. If you added one that references `ticket`,
`sp_rename` leaves it on `ticket_old`, and SQL Server refuses to drop that
table. Drop each such constraint before step 1:

```sql
ALTER TABLE comment DROP CONSTRAINT <foreign_key_name>;
```

Add it back after step 3:

```sql
ALTER TABLE comment ADD CONSTRAINT <foreign_key_name>
    FOREIGN KEY (ticket_number) REFERENCES ticket (number);
```
