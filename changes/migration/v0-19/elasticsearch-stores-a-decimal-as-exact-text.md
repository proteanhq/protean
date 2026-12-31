---
section: true
order: 110
checklist: migrate-data
---
## Elasticsearch stores a `Decimal` as exact text

The Elasticsearch adapter used to store a `Decimal` as a JSON number, which
kept about 16 significant digits. It now stores the exact value as text, in a
field, a list, a set and a dict. The text has no trailing zeros after the point
and no exponent:

| Value | Stored text |
| --- | --- |
| `Decimal("1.10")` | `1.1` |
| `Decimal("2.0")` | `2` |
| `Decimal("-3.10")` | `-3.1` |
| `Decimal("1E+25")` | `10000000000000000000000000` |
| `Decimal("-0")` | `0` |

Saves, `update_all()` and filters turn a `Decimal`, an `int` or a `float` into
this text. `update_all()` and filters use a `str` as you wrote it, so
`filter(amount="1.50")` misses the stored `1.5`. Pass `Decimal("1.50")` instead.
As before, `update_all()` raises `DatabaseError` for a `Decimal` that is `NaN` or
infinite.

A `Decimal` field, and a list, set or dict of `Decimal`, loads a saved
`Decimal("1.10")` as `Decimal("1.1")`. The two are equal. When you load an aggregate, a field with
`choices` holds the choice as you declared it, such as `Decimal("1.50")`.
`only()` returns `Decimal("1.5")` for the same choice.

A value object inside a list, a set, a dict or another value object is stored as
a JSON object. A `Decimal` in that object is stored as the text of `str()`, such
as `1.10` or `1E+25`, and loads as you saved it.

### Who is affected

- **Existing documents with a `Decimal` value**: They hold JSON numbers. They
  load without an error, but some filters miss them. `amount=Decimal("2")` looks
  for `2`, and the old document holds `2.0`. Save these documents again.
- **Existing documents with a `Decimal` identifier, and documents that link to
  them**: Protean 0.19 [refuses a `Decimal` identifier declared with
  `field()`](#an-identifier-declared-with-field-follows-the-identifier-rules)
  when Python creates the class. The documents hold the identifier and the link
  as a number such as `2.0`.
  [Change the identifier to `str`](#change-a-decimal-identifier-to-str).
- **Code that prints a loaded value**: Format the value with a fixed number of
  places, such as `f"{invoice.amount:.2f}"`.
- **Code that reads `only()` results**: A `Decimal` field in a `Record` is now a
  `Decimal`. It was the stored value, such as a `float`.
- **Fields annotated `list[Any]` that hold a `Decimal`**: The field now
  [refuses a `Decimal`](#free-form-json-annotations-accept-only-json-content) with
  `ValidationError`. Declare `list[Decimal]` to store one.
- **`dict[str, Any]` fields that hold a `Decimal`**: The field now
  [refuses a `Decimal`](#dict-fields-accept-only-json-content) with
  `ValidationError`. Declare `dict[str, Decimal]` to store one.
- **Code outside Protean that reads the index**: It receives text where it
  received a number.
- **Fields with a `converter` whose class has a `to_dict()` or a `model_dump()` that returns a
  `Decimal`**: The document holds that `Decimal` as text, so the field's validator
  receives a `str` where it received a number. Make the validator accept both. A
  `Decimal` field of a Pydantic model accepts both by default.
- **Custom models that map a `Decimal` field to `Integer()` or `Long()`**:
  Elasticsearch refuses the text of a value with a fraction, such as `1.5`, and
  the save raises `DatabaseError`. Map the field to `Double()` or `Keyword()`,
  and recreate the index.
- **Values with a text over 32766 characters**: In a `Decimal` field, or a list,
  set or dict of `Decimal`, a save and `update_all()` raise `DatabaseError` for a
  value whose text is longer, such as `1E-40000`. A filter raises it for the same
  value. The adapter used to store `1E-40000` as `0.0`. Round a value that small to
  zero before you save it.

Digits already lost cannot be recovered. A value with more than about 16
significant digits was rounded when it was saved. To correct it, save the
value again from its original source.

### Save existing documents again

Upgrade every process that writes to the index first, because a 0.18 process
still writes numbers. Then run this code for each aggregate and projection that
has a `Decimal` value. The next section covers an aggregate whose identifier was
a `Decimal`.

```python
# fragment
from protean import current_domain

repository = current_domain.repository_for(Invoice)
last_id = ""
while True:
    page = (
        repository.query.filter(id__gt=last_id).order_by("id").limit(1000).all()
    ).items
    if not page:
        break
    for invoice in page:
        # The assignment marks the aggregate changed, so `add()` writes it.
        invoice.amount = invoice.amount
        repository.add(invoice)
    last_id = page[-1].id
```

The code reads the pages in the order of the identifier, which `Invoice` names
`id`. When yours has another name, such as `invoice_number`, use that name in
`id__gt`, `order_by("id")` and `page[-1].id`. Keep `last_id = ""` for an integer
identifier too, because the index compares every identifier as text.

One assignment is enough, because `add()` writes the whole document. When the
aggregate holds only a link, assign any other field to itself. A child
entity has a document of its own. Assign the child's field to itself in the same
way, and then add the aggregate. Each save advances the aggregate's version. An
aggregate with `fact_events=True` also raises a fact event.

The index keeps its mapping. A list or set whose items the index maps to
`float` still matches about 7 significant digits in `any`, `overlap` and
`contains`. To match every digit, drop and recreate the index, then reindex the
data.

### Change a `Decimal` identifier to `str`

The examples change `ExchangeRate`, whose identifier is `value`. 0.18 used the
text of the identifier as the document id, such as `1.10` for `Decimal("1.10")`.
That text becomes the new identifier, so each document keeps its id. Back up the
index first.

1. Annotate the identifier `str`, and pass the text wherever your code passed a
   `Decimal`, as in `get("1.10")`:

    ```python
    # fragment
    class ExchangeRate(Aggregate):
        value: str = field(identifier=True, max_length=50)
        label: str | None = None
    ```

2. Write the text into the link of each document that points to an
   `ExchangeRate`. This example has the child index `rate_tier`:

    ```python
    # fragment
    from collections import defaultdict

    from elasticsearch.helpers import scan

    from protean import current_domain

    client = current_domain.databases["default"].get_connection()
    index = "exchange_rate"  # With NAMESPACE_PREFIX = "prod": "prod_exchange_rate"

    identifiers = defaultdict(list)
    for document in scan(client, index=index):
        identifiers[document["_source"]["value"]].append(document["_id"])

    links = {
        child["_id"]: child["_source"]["exchange_rate_value"]
        for child in scan(client, index="rate_tier")
    }
    ambiguous = {
        child_id: identifiers[link]
        for child_id, link in links.items()
        if len(identifiers[link]) > 1
    }
    if ambiguous:
        raise ValueError(f"Set the link of these children by hand: {ambiguous}")

    for child_id, link in links.items():
        if identifiers[link]:
            client.update(
                index="rate_tier",
                id=child_id,
                doc={"exchange_rate_value": identifiers[link][0]},
                refresh=True,
            )
    ```

    The old link kept about 16 significant digits, and `1.1` and `1.10` had the
    same link. When a child's link fits more than one identifier, the code raises
    `ValueError` before it changes any document. The error lists each such child
    with the identifiers its link fits. Write the text of the right one, such as
    `"1.10"`, into the child's `exchange_rate_value`, and run the code again.

3. Write the text into each `ExchangeRate` document:

    ```python
    # fragment
    for document in scan(client, index=index):
        client.update(
            index=index,
            id=document["_id"],
            doc={"value": document["_id"]},
            refresh=True,
        )
    ```

4. When the aggregate or a child entity has a `Decimal` value of its own,
   [save the documents again](#save-existing-documents-again). For a child, load
   each aggregate, assign the child's field to itself, and add the aggregate.

See [Field Mapping](../../reference/adapters/database/elasticsearch.md#field-mapping).
