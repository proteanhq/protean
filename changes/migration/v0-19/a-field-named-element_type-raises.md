---
section: true
order: 300
checklist: migrate-data
---
## A field named `element_type` raises

`element_type` is a reserved field name. An aggregate, entity, value object,
command, event, query, projection or process manager that declares a field with
this name raises `IncorrectUsageError` when Python creates the class. So does a
class that lists its element base and a mixin that declares the field, as in
`class Book(LabelMixin, Aggregate)`. The message names the field and the class.

In 0.18, a class registered when its body declared the field in one of these
forms:

- A bare annotation, such as `element_type: str`. The element's kind, such as
  `"AGGREGATE"`, became the default.
- A scalar field function, such as `String(default="retail")`. The element's
  kind replaced the declared default.
- A plain default, such as `element_type: str = "retail"`. The field kept its
  default.

A plain mixin listed before the element base registered with a bare annotation,
and the element's kind became the default. With a plain default or a field
function on that mixin, the class raised an error that did not name the field. A
mixin listed after the element base registered and added no field.

### Rename the field { #rename-the-element_type-field }

1. Rename the field, such as to `category`.
2. On an aggregate, entity or projection that a database provider stores, keep
   the stored name in its
   [database model](../change-state/database-models.md#renaming-a-stored-column).
   Write `category = sa.Column("element_type")` for a SQL database, or
   `category = "element_type"` for Elasticsearch.
3. On a value object that such an element holds in a field `label`, keep the
   column under `label_category` in the database model of that element, as in
   `label_category = sa.Column("label_element_type")`.
4. When the 0.18 code declared the field with a bare annotation or a scalar call such
   as `String()`, correct each stored value that holds the element's kind.
5. Delete the cached entries of a cache-backed projection. A cache stores a
   projection under its field names, and an entry with the old key raises
   `ValidationError` when read.
6. On a process manager, or on a value object that one holds, let every active
   instance complete before you deploy. A saved instance with the old key loads
   with `category` set to `None`, also with `renamed_from`. A held value object
   with the old key loads as a plain dict.
7. On a command or event, add
   [`renamed_from="element_type"`](../../reference/fields/arguments.md#renamed_from) to the
   renamed field. Stored messages that hold the old key then load.
8. On a value object that a command holds, process every stored command that
   still waits for its handler before you deploy. A stored command or event
   with the old key in its nested dict raises `DeserializationError` when read,
   also with `renamed_from` on the value object's field.
9. On a value object that an event holds, bump the event's `__version__` and
   register an [upcaster](../consume-state/event-upcasting.md) that
   renames the key inside the nested dict:

    ```python
    # fragment
    class BookAdded(Event, part_of=Book):
        __version__ = 2
        book_id: str | None = None
        label: Label | None = None


    class UpcastBookAddedV1ToV2(
        Upcaster,
        event_type=BookAdded,
        from_version=1,
        to_version=2,
    ):
        def upcast(self, data: dict) -> dict:
            label = data["label"]
            if label is not None:
                label["category"] = label.pop("element_type")
            return data
    ```
