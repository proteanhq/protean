# `protean upgrade`

`protean upgrade <path>` rewrites the old forms in the `.py` files under `<path>` as the forms of this release, in place. An old form is one of these:

- an element decorator, such as `@domain.aggregate`
- a call of an element decorator method, such as `domain.aggregate(Order)`
- a `register()` call that passes element options, or that sits in its domain's folder
- a `register_database_model()` call
- a `Base*` name, such as `BaseAggregate`
- a field declared with `String`, `Text`, `Integer`, `Float`, `Decimal`, `Boolean`, `Date`, `DateTime`, `Status`, `List`, `Dict`, `Auto`, `Identifier`, `ValueObject`, `ValueObjectFromEntity`, `HasMany`, `HasOne`, `Reference` or `Custom`
- a field of a child entity with the name of its [link](#the-link-of-a-child) to the parent, also in the new form, when a field of the parent now adds that link
- a call to a [child method](#child-methods), such as `order.add_items(item)`
- a [value object class](#value-objects-made-from-an-entity) from `value_object_from_entity()`
- a method with Pydantic's `@computed_field`, which the command [reports and leaves unchanged](#computed-fields)
- a [stored name, table name or SQL index](#database-models) on an element: `referenced_as`, `schema_name` or an `Index.from_sql(...)` entry

The command reads the source and imports none of it, so it runs on code that no longer loads.

The command also lists the [old forms it only reports](#old-forms-the-command-only-reports), such as `Order({"name": "x"})`, with a fix to make by hand.

`protean upgrade --check <path>` lists each old form with its fix and writes no file. With `--domain`, it also loads the domain and runs the readiness checks. The readiness checks report what needs attention when a domain moves to a newer Protean, with remediation.

```
protean upgrade src/
protean upgrade --check src/
protean upgrade --check . --domain=my_app
protean upgrade --check . --domain=my_app --format=json
```

## Options

| Option             | Default           | Description                                                                                                                                                                                                      |
| ------------------ | ----------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `<path>`           | required          | Folder or `.py` file to rewrite or check                                                                                                                                                                         |
| `--check`          | off               | List the old forms and write no file                                                                                                                                                                             |
| `--domain` / `-d`  | none              | Path to the domain module (e.g. `my_app.domain`), to run the readiness checks too. Only with `--check`                                                                                                           |
| `--format` / `-f`  | `rich`            | Output format: `rich` or `json`. Only with `--check`                                                                                                                                                             |
| `--opportunities`  | off               | Report shipped capability the domain still hand-rolls, instead of the readiness checks (see [Opportunities](#opportunities-what-you-hand-roll-that-the-framework-now-ships)). Only with `--check` and `--domain` |
| `--pinned-version` | installed Protean | The version the domain is pinned to, for `--opportunities`. Only with `--check` and `--domain`                                                                                                                   |

The readiness checks initialize the domain, so the schema check can read the configured databases. `--opportunities` skips that step. Its detectors only read your source, so the mode runs with the databases and brokers down.

## What the rewrite changes

The rewrite turns each old form into a class statement, as [ADR-0051](https://docs.proteanhq.com/dev/adr/0051-declare-an-element-with-a-class-statement/index.md) describes. The base of the element kind joins the class's bases, and the decorator's options become keywords of the class statement:

```
# fragment
# Before
@shop.aggregate(stream_category="orders")
class Order(AuditMixin):
    pass


# After
class Order(AuditMixin, Aggregate, stream_category="orders"):
    pass
```

- **Decorators:** each of the 18 element decorators becomes its base: `@shop.event` becomes `Event`, `@shop.value_object` becomes `ValueObject`, and so on. A class that already names the base, under its own name or an alias such as `from protean import Aggregate as Agg`, or the matching `Base*` name, lists it once.
- **Kind calls:** a call such as `shop.aggregate(Cart, stream_category="carts")` that is not a decorator changes the same way as `register()` with options.
- **`register()` with options:** the options move to the class statement of a class in the same module. The command deletes the call when the class sits in its domain's folder, and keeps `shop.register(Order)` outside every folder. It deletes the call in both places when the class becomes abstract. It leaves a call in a `with pytest.raises(...)` block unchanged. A decorator without options and one `register()` call with options merge into one class statement.
- **`register()` without options:** inside the domain's folder the command deletes the call when the class is declared in the same module. It also deletes the call when an import names the class and the module that declares the class sits in the same domain's folder. The command follows a name that the imported module imports from another module. It keeps a call in a `with pytest.raises(...)` block.
- **Renamed options:** `is_event_sourced=` becomes `event_sourced=`. When both are given, `event_sourced=` wins.
- **`Base*` names:** each `Base*` name becomes the name `protean` exports, such as `Aggregate` for `BaseAggregate`, in class headers and in every other use in the module, such as `isinstance(message, Command)`. A use inside a function that binds the old name, such as a parameter called `BaseAggregate`, stays as it was. When a function around a use binds the new name, such as a parameter called `Command`, the module imports the new name under the old one, as in `from protean import Command as BaseCommand`, and keeps each use. It does the same when the scope of the import, or a class inside that scope, binds the old name a second time.
- **Imports:** the added bases join a `from protean import ...` line that runs before their first use, or a new one. The new line goes before the first import outside the standard library, counting only the imports above that first use. With no such import, it follows the last import above the first use, or the module docstring, after a blank line. In a module with neither, it opens the module, followed by the blank lines that ruff's formatter puts after an import. An import of a `Base*` name from any `protean` submodule, such as `protean.core.aggregate`, moves to `from protean import ...`. The command deletes a module-level `from` import of the domain object when the module it names binds the domain with `Domain(...)`, the rewrite removed the last use of the name, and the module's `__all__` does not list it. An import of a name that the module re-exports from another module stays. Run your import sorter and formatter on the rewritten files, because the command does not reorder or group the import statements that the module already has.
- **The `ValueObject` field:** the rewrite adds the `ValueObject` base to a module that also imports the `ValueObject` field. When a use of the field stays, or `__all__` lists the name, the import binds the field to another name, so the name `ValueObject` stays free for the base. That import raises `ImportError` on this release, so [rewrite each use that stays](https://docs.proteanhq.com/dev/guides/migration/v0-19/#the-valueobject-field-is-removed) by hand. When no use of the field is left and `__all__` does not list the name, the command removes the import.

The command keeps the text outside each rewrite byte for byte. The exceptions are these changes to blank lines, comments and statements around a rewrite:

- It removes the blank lines before a deleted call when a blank line or the end of the file follows the call.
- It removes the blank lines before a deleted import when a blank line or the end of the file follows the import. The blank lines before the import stay when a new import takes its place.
- It deletes the comment at the end of a line that it deletes.
- It treats deleted calls and imports on consecutive lines as one deletion, unless it adds a line between them.
- It removes the blank lines that a deleted import on the first line would leave at the top of the file.
- It puts one blank line after a new standard-library import that opens its own group, unless a blank line already follows.
- It removes the blank lines after a deleted field declaration that opens the class body, and keeps the blank lines before it. For a deleted declaration further down the body, it removes the blank lines before the declaration when a blank line or the end of the file follows. It also removes the blank lines between two deleted declarations.
- It writes `pass` in place of a deleted call that is the only statement in its block, or that shares its line with other code. It does the same for a deleted field declaration. When it deletes every statement of a class, it writes `pass` in place of the first one.
- It writes the class name in place of a deleted call whose result the module assigns to another name, such as `Order2 = shop.aggregate(Order)`.
- It puts blank lines before a `register()` line that it adds after a class: two at module level and one in an indented block, such as a function body. The `register()` line of a value object class that it writes follows that line with no blank line between them.
- It adds blank lines above a [value object class that it writes](#value-objects-made-from-an-entity) until there are two. When the class takes the place of a deleted import or call, the blank lines before the deleted line go first. It adds blank lines in the same way below a class that replaces a `value_object_from_entity()` assignment, unless the file ends there.
- It moves a comment at the end of such an assignment to the first line of the class.

## Field declarations

The field pass rewrites a call that a module imports from `protean.fields`, `protean.fields.association`, `protean.fields.basic`, `protean.fields.containers`, `protean.fields.embedded` or `protean.fields.simple`. It recognizes an alias and a call through the imported `protean.fields` module. A same-named class of your application does not match, and neither does a name that the class body binds again.

After it rewrites a field, the command removes each old import at the top level of the module that only the rewritten fields used, such as `from protean.fields import String` or `import protean.fields.simple as s`. It lists these uses as `OLD_FIELD_IMPORT` and leaves them unchanged:

- an import of a removed name, or of `protean.fields.simple` or `protean.fields.containers`, that stays in the file
- a removed name read through a module that the file imports at its top level, such as `fields.HasMany`
- a removed name read through a star import, when every star import in the file is from `protean.fields` or from its `association`, `base`, `basic`, `containers`, `embedded` or `simple` module

An import gets no finding of its own when each of its uses is in a form that the command lists as left unchanged. [Limits of `OLD_FIELD_IMPORT`](#limits-of-old_field_import) lists the uses that the command misses.

The call must assign one name directly in a class body. The pass accepts an assignment, an annotated assignment, or a call used as the annotation:

```
class Order(Aggregate):
    name: str = field(max_length=50)
    count: int = 0
    tags: list[str] = field(default_factory=list)
```

The annotation maps `String` and `Text` to `str`, `Integer` to `int`, `Float` to `float`, `Decimal` to `decimal.Decimal`, `Boolean` to `bool`, `Date` to `datetime.date`, and `DateTime` to `datetime.datetime`. `Status(E)` and an Enum passed to `choices=` use the Enum as the annotation. `List()` becomes `list[Any]`, and `Dict()` becomes `dict[str, Any] | list[Any]`. A typed `List` uses its item type. `List(content_type=dict)`, `List(content_type=Dict)`, and `List(content_type=Dict())` become `list[dict[str, Any]]`.

A required field has no default. An optional scalar with no default gets `| None` and a `None` default, unless it is an identifier, an `auto()` field or a `timestamp()` field. An optional `List` or `Dict` gets a `list` or `dict` factory. A call with both `required=True` and a default keeps the default. A required text field with a `None` default gets `min_length=1`, so it keeps refusing `""`. A literal stays a value default. A mutable display, a lambda, a builtin type, a function or class in the module, and a recognized `datetime` or `uuid` callable become factories. A named default counts only when one unconditional module-level statement binds the name and no other module-level, class-body or `global` statement binds it. A name that a function around the class binds does not count. A named mutable display also needs every read of the name to be a `default=`. An Enum name follows the same binding rule, and the class body must not bind it. A named `indexes` value follows the rule too, except that the command does not check the functions around the class. When such a function binds the name, the command still reads the module-level value. A class counts as an Enum when its module imports the base class from `enum` itself, and binds that name to nothing else. A named `indexes` list or set also needs every read of the name to be an `indexes` value. A default that the source cannot sort stays unchanged, and the fix names both `default=` and `default_factory=`.

Positional arguments become their parameter names. Other options keep their source order. A `via=` comes after them, and the default or factory comes last. A tuple of `choices` becomes a list. `pickled` on `List` goes away. `error_messages` renames `invalid` to `type` and `invalid_choice` to `choices`. An optional text field with no `min_length` gets `min_length=0` when its default is `""`, a module constant that holds `""`, or the `str` factory.

A `transitions` map names each state as a member of the Enum. In a map written in the call, the pass writes the member for each value, so `"DRAFT"` becomes `OrderStatus.DRAFT`. A map passed by name keeps its source when all of these are true. The same conditions cover a list, a tuple or a set of targets passed by name:

- One module-level statement assigns the name a map or targets written in that statement, and the name meets the binding rule for a named default. The pass leaves the call unchanged when the statement assigns another name (`MOVES = OTHER`), when the class body binds the name or when an import provides it.
- Each state that the assigned map or targets hold is a member.
- Each use of the name in the module only reads the map or the targets. These uses count as reads: a comparison such as `state in MOVES[current]`, a `for` loop or a comprehension over the name, star unpacking such as `[*MOVES]`, a call of `keys()`, `index()` or `count()`, and the `transitions` of a field. When the module assigns the map, its targets or a dict that holds the map to a second name, the same rule covers that name. Any other use counts as a change. Two examples are passing the map to a function and calling `get()`, `items()`, `values()` or `copy()`, because the code can then edit its lists.

The pass leaves a call with any other named map or named targets unchanged.

The pass adds `field`, `auto` or `timestamp` from `protean.fields` only when a statement needs it. It reuses an existing import of the same function, including an alias. It removes each field-function import that has no use left and that `__all__` does not export. Standard types reuse the module's unconditional `datetime`, `decimal`, `typing` and `uuid` bindings that no module-level or class-body name rebinds, or the pass adds the needed import. A deleted declaration goes with the comment at the end of its line. The comment at the end of a `value_object_from_entity()` assignment moves to the first line of the class that replaces the assignment. Other comments and line endings outside a rewritten statement stay as they were.

`OLD_FIELD_FUNCTION` shows the exact new statement, or says to delete the line. A child's line that the command [deletes](#the-link-of-a-child) needs no new form. Of the rules below, it follows only those on several calls in one statement, on a conditional import, and on unpacked or too many positional arguments. The rules in [Associations and references left unchanged](#associations-and-references-left-unchanged) add others.

The pass leaves the call unchanged and explains the manual fix in these cases:

- The call sits outside a class field statement. A `ValueObject`, `ValueObjectFromEntity`, `HasMany`, `HasOne` or `Reference` there needs an annotation on each class that declares the field. A `Custom` call there needs an annotation with `field(...)` on each of those classes. Any other field call there needs a shared field type.
- The statement holds more than one field call.
- A quoted annotation holds the only field call of the statement, such as `name: "String(max_length=50)"` or `name: "String(max_length=50)" = None`. Remove the quotes, then run the command again. When the statement also assigns a field call, the pass reads the assigned call. A quoted `Auto(increment=True)` gets [`INCREMENT_REMOVED`](#old-forms-the-command-only-reports) instead.
- An argument spans lines in a way that the new statement cannot hold. Write it on one line, then run the command again.
- A conditional import binds the field function.
- The call unpacks arguments, passes too many positional arguments, repeats an argument, or declares both `default=` and a non-`None` `default_factory=`.
- The call uses `referenced_as`, and the command [leaves the stored name](#stored-names-table-names-and-indexes-left-unchanged).
- The call uses an option that `field()` does not declare. The rules in [Identifiers and time roles](#identifiers-and-time-roles) cover `auto_now` and `auto_now_add`, and cover `increment`, `identity_strategy`, `identity_type` and `identity_function` on `Auto`.
- A `Decimal` call sets only one of `precision` and `scale`. Protean 0.19 [needs both or neither](https://docs.proteanhq.com/dev/guides/migration/v0-19/#a-decimal-field-declares-precision-and-scale-together). Add the missing one, then run the command again.
- The `required` value is not one of the constants `True`, `False` and `None`. This rule does not cover `HasMany` or `HasOne`, because the pass ignores their `required` value.
- A `List` call declares `Status` as its item type. The call needs a shared field type.
- Another item type has options or has no supported annotation. An association, a custom field, or `List(content_type=list)` needs a shared field type. A `ValueObjectFromEntity(...)` item with no options [becomes a class](#value-objects-made-from-an-entity).
- A `Dict` call declares a `value_type` other than `ValueObject` or `ValueObjectFromEntity`. Choose `dict[str, Any]` or a shared value-object type by hand.
- The source cannot resolve an Enum or sort a default.
- An Enum has `Enum` as its only base, and one of these holds. A field takes no such Enum. Change the values, then run the command again.
  - The literal values are not all `str` or all `int`, such as `0.5`, or `"a"` beside `1`.
  - A value calls `datetime.date`, `datetime.datetime`, `datetime.time`, `datetime.timedelta`, `decimal.Decimal` or `uuid.UUID`, such as `datetime(2026, 1, 1)`.

The pass reads only a value that the class body assigns to one name, as in `A = 0.5`. It skips `A = B = 0.5` and `A, B = 0.5, 1.5`. It does not check a value that makes any other call, such as `float("inf")` or `frozenset({1})`. This rule does not cover an Enum with a method that assigns `_value_`. When `Enum` is the only base and this rule does not apply, the Enum does not stop the rewrite. The rewritten class raises an error when the values are not all `str` or all `int`.

- An Enum with members has two bases, one of the types below and then `Enum`, as in `class Rate(float, Enum)`, and none of its methods assigns `_value_`. Its values are not text or whole numbers. Change the Enum, then run the command again. The types are `bytes`, `complex`, `float`, `frozenset`, `tuple`, `datetime.date`, `datetime.datetime`, `datetime.time`, `datetime.timedelta`, `decimal.Decimal` and `uuid.UUID`. The pass rewrites a field whose Enum has another type there, such as `bytearray`. The class raises an error when that type gives values other than text or whole numbers.
- The call sets a length, a numeric bound, `pattern`, `precision`, `scale` or `sanitize`, and the new annotation does not take that option. Examples are `Integer(max_length=5)`, `DateTime(sanitize=True)` and `String(choices=Channel, pattern="x")`. Remove the option, then run the command again. When the pass rewrites a `Status(E)` call or a call that passes an Enum to `choices=`, it drops `max_length`, `min_length` and `sanitize`. It leaves a `Custom(E)` call that sets one of them. This rule does not cover an option set to `None`.
- A `List` or `Dict` call sets `choices`. Write the annotation by hand with an Enum as the type of each item, as in `list[Channel]`. When the values are neither text nor whole numbers, write a shared field type, such as `type Rate = Annotated[Decimal, field(choices=[Decimal("0.5")])]`, and use it as in `list[Rate]`.
- A list or tuple of `choices` is empty, or holds a literal of another type than the field, as in `Float(choices=[1, 2])`. Change `choices`, then run the command again.
- The source does not show that each state in `transitions` is a member of the Enum, or a comment sits inside a state that the pass would rewrite. Write the map in the call with members, then run the command again.
- The field has no Enum, its default breaks a limit of the same call, and the source shows both values, as in `Integer(min_value=1, default=0)`. The pass compares a number with `min_value`, `max_value`, `greater_than` and `less_than`, and a text with `min_length` and `max_length`. It compares a text or a number with a list or tuple of `choices` that is not an Enum. `field()` refuses such a default. Change one of the two, then run the command again.
- A required `String`, `Text` or `Identifier` has the default `""`, which the old field refuses. Remove `default=` or `required=True`.
- `error_messages` is not a readable dictionary with string-literal keys, or a key has no check on the rewritten field.
- A `String`, a `Text`, or an `Identifier` without `identifier=True` has no maximum, and it has `unique=True`, is a key column of an `Index`, or has an `indexes` value the pass cannot read. A field that the SQL of an `Index.from_sql(...)` names stays too, on the element or on its database model. Add `field(max_length=..., unique=True)` after choosing the length. The same rule covers an `Auto` without `identifier=True` on a `string` domain, which takes `auto(max_length=..., unique=True)`.
- Another binding in the class body, a function around the class or the module already owns the name the new statement would need for `field()`, `auto()` or `timestamp()`.
- The class, a function around it or the module rebinds a builtin name that the new statement needs, such as `str` or `list`.

### Limits of `OLD_FIELD_IMPORT`

The command gives no finding for these uses. Search for them yourself:

- a use through a module that a function imports, such as `fields.HasMany` after `from protean import fields` in the function body
- a removed name in `__all__` that the file takes from a star import, as in `__all__ = ["HasMany"]` after `from protean.fields import *`
- a removed module read through its package, such as `fields.containers` after `from protean import fields`
- an import of a field name from another module of your project, such as `from shop.types import Integer`, when `shop/types.py` imported `Integer` from `protean.fields`. When the command rewrites the fields of `shop/types.py`, it removes that import, and the other module then raises `ImportError`.

The command reports these uses, which need no change, and exits `1`:

- a string in a `Literal` that has the text of a removed name, such as `Literal["Text", "Date"]`, in a file with `from protean.fields import *` and no star import from another package
- an attribute of a comprehension variable that has the name of an imported module, as in `[fields.Text for fields in rows]` after `from protean import fields`

When a file imports a removed module twice, as in `import protean.fields.simple` and `import protean.fields.simple as s`, the command can remove one import and still list it. Run `protean upgrade --check` again to see the imports that are left.

## Identifiers and time roles

The field pass rewrites `Auto` and `Identifier` by the element kind of the class. It reads the kind from a decorator, a call such as `domain.aggregate(Order)` in the same module, or a Protean base class. A class with none of these takes the kind of a base class in the same module.

```
import datetime

from protean import Aggregate, Command
from protean.fields import auto, field, timestamp


class Order(Aggregate):
    order_id: str = auto(identifier=True)
    customer_id: str | None = None
    placed_at: datetime.datetime = timestamp(on="create")
    updated_at: datetime.datetime = timestamp(on="save")


class PlaceOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)
```

| Old field                                                                      | Class                                                                               | New value                                                   |
| ------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------- | ----------------------------------------------------------- |
| `Auto(identifier=True)` or `Identifier(identifier=True)`                       | Aggregate, entity, projection, process manager                                      | `auto(identifier=True)`                                     |
| `Auto(identifier=True)` or `Identifier(identifier=True)`                       | Command, event, query                                                               | `field(identifier=True)`                                    |
| `Auto(identifier=True)` or `Identifier(identifier=True)` with its own function | Each of these kinds, except an aggregate, entity or projection on a `string` domain | `field(identifier=True, default_factory=...)`               |
| `Auto()` with no Enum in `choices`                                             | Every class except a value object                                                   | `auto()`                                                    |
| `Identifier()`                                                                 | Every class                                                                         | The same as `String()`, on `str`                            |
| `String`, `Text` or `Integer` with `identifier=True`                           | Every class                                                                         | `field(identifier=True)` with the other options of the call |
| `DateTime(auto_now_add=True)` or `Date(auto_now_add=True)`                     | Every class                                                                         | `timestamp(on="create")`                                    |
| `DateTime(auto_now=True)` or `Date(auto_now=True)`                             | Every class                                                                         | `timestamp(on="save")`                                      |

An identifier's own function is a factory in `default=` or `default_factory=`. On a domain with the `function` strategy, `identity_function=` counts too. With another strategy, the pass drops `identity_function=`, because Protean never called it. An `Auto()` without `identifier=True` that sets `identity_function=` stays unchanged on a domain with the `function` strategy.

The pass drops a false `identifier`, `increment`, `auto_now` or `auto_now_add`. It also drops a `default` or `default_factory` beside a time option.

`timestamp()` accepts only `datetime.datetime`. A command, an event, a query and a value object refuse `on="save"`. The rewritten class raises on import in both cases, and the error names the form to write.

On an aggregate or an entity that is not event-sourced, and on a projection without `cache`, an old time field with no default had no value until the first save. The new field takes its value at construction. The command reports no finding for this change.

The command reads `event_sourced` and `cache` from the class statement, a decorator, or a call such as `domain.register(Order, event_sourced=True)` in any module it reads. For the rewrite of a field, a value that is not a constant counts as set. So does an option that `**options` can hold. [`EVENT_SOURCED_FIELD_NOT_APPLIED`](#old-forms-the-command-only-reports) reads only a literal `True`. A class does not take these options from its base class.

### Identity settings

The domain's `identity_type` gives the annotation of each rewritten `Auto`, and of each rewritten `Identifier` with `identifier=True`:

| `identity_type` | Annotation  |
| --------------- | ----------- |
| `string`        | `str`       |
| `integer`       | `int`       |
| `uuid`          | `uuid.UUID` |

The command reads `identity_type` and `identity_strategy` without importing the project. For a module in a domain's folder, it searches for the config file from that folder. For another module, it searches from the module's own folder. The search order is the one [`Domain` uses](https://docs.proteanhq.com/dev/reference/configuration/index.md). With no config file, the defaults apply.

For a module in a domain's folder, a dictionary passed as `Domain(config=...)` replaces the config file, and the defaults fill its missing keys.

A domain owns no folder when it passes `**options` or a `root_path` other than `None` or `__file__`, or when a module calls `init(traverse=False)` on it. Its modules take their settings from a config file, or from the domain whose folder holds them. When no domain's folder holds a module, the command compares the config file with the `config=` of each such domain at or above the module. It skips a domain when a folder that `domain.init()` does not read, or a folder with its own config file, lies between the domain file and the module. The command leaves the identifiers unchanged when the identity settings differ, or when `*args` or `**options` may hold the `config` of such a domain. A `config=` stated beside `**options` is the one the command compares.

When `<path>` is one file and no `pyproject.toml` sits at or above it, the command reads a domain file only from the folder of `<path>` and the folders below. To use a `config=` in another domain file, pass the folder that holds that file.

The section that `PROTEAN_ENV` names applies in a dictionary and in a config file. In a config file, the command replaces `${VAR}` in the two identity values, and in the `provider` of a database that [a stored name needs](#the-adapter-of-each-element). When a variable in an identity value is unset and has no default, the run stops with an error before it writes a file.

### Identifiers and time fields left unchanged

- The module does not state the element kind of a class with `Auto(identifier=True)` or `Identifier(identifier=True)`.
- The command cannot read the identity settings. `config=` is not a dictionary with literal identity values, the config file is not valid, a value is not one Protean defines, or the domains of one folder disagree. A domain that owns no folder passes a `config=` whose identity settings differ from the config file, or unpacks `*args` or `**options` that may hold a `config`.
- A statement after `Domain(...)` can change `identity_strategy` or `identity_type`, such as `domain.config["identity_type"] = "integer"`. The command also follows the domain, or its `config`, into a module-level function when the call states it as the argument for a named parameter, as in `setup(domain)`. The function must not assign that parameter again. The command can miss a change made in any other way. Examples are a domain passed to a method or through `*args` or `**kwargs`, a change through `setattr()` or `__setitem__()`, and a change through a variable such as `shop` after `shop = domain`. Check the rewritten identifiers of a project that has such a change.
- An identifier that needs a length has none. The command lists it as `IDENTIFIER_NEEDS_MAX_LENGTH` when the [length rule](#identifiers-that-need-a-length) reads its call.
- `Auto` sets `increment=True`. The command lists it as [`INCREMENT_REMOVED`](#old-forms-the-command-only-reports), with the call to write.
- `identity_strategy` or `identity_type` on the call is not a string literal equal to the domain's setting.
- An identifier has a constant default, a `None` default, or a default the pass cannot sort.
- An identifier sets `init=False`, and the new form is a `field()` with no factory. Nothing would set its value.
- `Auto()` without `identifier=True` has a default.
- `Auto()` without `identifier=True` sets `identity_function` on a domain with the `function` strategy. Write `field(default_factory=...)` with the function.
- `identity_function` is a string on a domain with the `function` strategy.
- A `String` or `Text` with `identifier=True` has no `max_length`, on an aggregate, an entity, a projection or a class of unknown kind.
- An `Auto`, or an `Identifier` with `identifier=True`, sets an option that the domain's identity type refuses. Every type refuses `precision`, `scale` and `transitions`. `str` and `uuid.UUID` refuse `min_value`, `max_value`, `greater_than` and `less_than`. `int` and `uuid.UUID` refuse `max_length`, `min_length`, `pattern` and `sanitize`.
- An `Auto`, or an `Identifier` with `identifier=True`, sets `choices` on an `integer` or `uuid` domain.
- An `Auto` or `Identifier` with `identifier=True` sets `choices` with no `max_length`, on an aggregate, an entity or a projection. Add `max_length=`.
- An identifier or an `Auto` sets `choices` to an Enum.
- A `Date`, `DateTime`, `Float`, `Decimal` or `Boolean` sets `identifier=True`. An identifier is `str`, `int` or `uuid.UUID`.
- A call with `auto_now` or `auto_now_add` sets an option that `timestamp()` refuses: `max_length`, `min_length`, `pattern`, `sanitize`, `min_value`, `max_value`, `greater_than`, `less_than`, `precision`, `scale` or `transitions`.
- A value object declares `Auto()`, or an `Auto` or `Identifier` with `identifier=True`.
- A call sets both `auto_now` and `auto_now_add`, or sets one on a field that holds no time.
- A `List`, `Dict`, `Status`, `ValueObject` or `Reference` sets `identifier=True`.
- The value of `identifier`, `increment`, `auto_now` or `auto_now_add` is not one of the constants `True`, `False` and `None`.

## Value objects, children and references

The annotation names the value object or the child entity. A `Reference` to another aggregate becomes a plain field that holds the identifier.

```
# fragment
# Before
class Order(Aggregate):
    address = ValueObject(Address)
    items = HasMany(OrderItem)
    shipment = HasOne("Shipment")
    buyer = Reference(Customer)


class OrderItem(Entity, part_of=Order):
    order = Reference(Order)
    sku = String(max_length=20)


# After
class Order(Aggregate):
    address: Address | None = None
    items: list[OrderItem] = field(default_factory=list)
    shipment: "Shipment | None" = None
    buyer_id: str | None = None


class OrderItem(Entity, part_of=Order):
    sku: str | None = field(max_length=20, default=None)
```

| Old field                                                                          | New field                                                                   |
| ---------------------------------------------------------------------------------- | --------------------------------------------------------------------------- |
| `ValueObject(Address)`                                                             | \`Address                                                                   |
| `ValueObject(Address, required=True)`                                              | `Address`                                                                   |
| `List(content_type=ValueObject(Address))` or `List(ValueObject(Address))`          | `list[Address] = field(default_factory=list)`                               |
| `List(ValueObject(Address), required=True)`                                        | `list[Address]`                                                             |
| `Dict(value_type=ValueObject(Address))` or `Dict(ValueObject(Address))`            | `dict[str, Address] = field(default_factory=dict)`                          |
| `Dict(ValueObject(Address), required=True)`                                        | `dict[str, Address]`                                                        |
| `HasMany(OrderItem)`                                                               | `list[OrderItem] = field(default_factory=list)`                             |
| `HasOne(Shipment)`                                                                 | \`Shipment                                                                  |
| `Reference(Customer)`, on a class that is not a child of `Customer`                | The type of the identifier of `Customer`, followed by \`                    |
| `Reference(Customer, required=True)`, on a class that is not a child of `Customer` | The type of the identifier of `Customer`, under the name of the stored link |

A quoted class name stays quoted. An optional one takes `None` inside the quotes, as in `"Shipment | None"`.

The command resolves a bare name through the module's own classes and its imports. It resolves a quoted name the same way first. For a quoted name with no import, it then reads the class statements at the top level of each module in the same domain's folder, outside any `if` or `try` block. The name resolves when one of these statements has it and no other does. The command finds no class through a star import, in the module itself or in a package that the module imports from. Import the class by name from the module that declares it.

The pass drops `required` and `referenced_as` from `HasMany` and `HasOne`, because Protean 0.18 ignored both. It keeps `min_length` and `max_length` on `HasMany`, and `validators`, `frozen` and `init` on both. Protean 0.18 ignored these options too, and the new field applies them.

The pass keeps the `default` of a `ValueObject`, and the new field applies it at a different time. Protean 0.18 used the default when the code passed or assigned `None`, and left an optional field empty when the code omitted the argument. With `required=True`, omitting the argument raised `ValidationError`. The new field uses the default when the code omits the argument. With a default other than `None`, the new annotation does not allow `None`, so passing or assigning `None` raises `ValidationError`. With `default=None`, the new field accepts `None` and keeps it.

### The link of a child

Each child stores its parent's identifier in a link. The new form names the link `<parent>_id`, with the parent's class name in snake case. The old form names it after the parent's identifier, such as `book_isbn`. The pass writes `via=` where the two names differ, so the stored column keeps its name:

```
# fragment
# Before
class Book(Aggregate):
    isbn = String(identifier=True, max_length=13)
    comments = HasMany("Comment")


# After
class Book(Aggregate):
    isbn: str = field(identifier=True, max_length=13)
    comments: list["Comment"] = field(via="book_isbn", default_factory=list)
```

A `via=` in the source stays, unless it names `<parent>_id` on a class that no other class extends. An identifier that sets `referenced_as` gives the link that name, as in `book_code`.

The parent's field adds the link and the parent object to the child. The pass therefore deletes the child's `Reference` to its parent. It also deletes a child field that has the link's name and holds one plain value. Such a field is an old scalar, `Auto` or `Identifier` call, a `Custom` call over `str`, `int` or `uuid.UUID`, or an annotation of one type, such as `str | None`. The type in the annotation is from outside the project and is no built-in container, such as `list` or `set`. When another field has that name, the command leaves the parent's field. Examples are a `Status`, `List` or `Dict` call, a `ClassVar`, a `Custom` call over any other type, and an annotation that names a built-in container or a class of the project.

Each deleted line gives an `OLD_FIELD_FUNCTION` finding whose fix says to delete the line. The fix also names each option that the line set, such as `unique` or `max_length`, because the new link does not apply it. A class with no statement left gets `pass`.

The parent's field and the child's lines change together. When the command cannot rewrite one of them, it leaves them all. The finding at a line that stops the rewrite gives the reason, and the other findings name each such line. When the line that stops the rewrite is a field in the new form, the other findings also give its reason.

When the new form of another child field would declare the link's name, the command leaves that field too while the parent's field stays.

A run on one file still reads the rest of the project, and writes only that file. Run the command on the other file of the pair before you load the domain.

### References to another aggregate

The new field takes the name of the stored link. That name is `referenced_as` when the call sets it, or the field name followed by the target's identifier. With `customer_code` as the identifier of `Customer`, `buyer = Reference(Customer)` becomes `buyer_customer_code`.

The annotation is the type of the target's identifier:

| Identifier of the target                                                               | Annotation                                                     |
| -------------------------------------------------------------------------------------- | -------------------------------------------------------------- |
| `String` or `Text`                                                                     | `str`                                                          |
| `Integer`, or `Auto` with `increment=True`                                             | `int`                                                          |
| `Auto` with `identity_type=`                                                           | The type it names                                              |
| A field annotated `str`, `int` or `UUID`, such as `code: int = field(identifier=True)` | The type in the annotation                                     |
| Any other `Auto`, an `Identifier`, or the `id` that Protean adds                       | The [identity type](#identity-settings) of the target's domain |

`REFERENCE_ATTRIBUTE_REMOVED` marks each rewritten reference. The class no longer has the `buyer` attribute or the `buyer` constructor keyword. Pass the identifier in place of the object, and load the `Customer` from its repository. A bare `str` does not state which aggregate the field names. A shared identifier type does: declare `type CustomerId = str`, and annotate both fields with it.

A fact event copies the plain fields of its aggregate, and leaves out a `Reference` with its link. The fact event of a rewritten class therefore gains the new field. With `required=True` on the old `Reference`, a stored fact event with no such field raises when Protean builds it. A value object from a `value_object_from_entity()` call that stays in the code gains the field too. A [value object class](#value-objects-made-from-an-entity) that the command writes in the same run leaves the field out.

### Associations and references left unchanged

- The command cannot [resolve the class name](#value-objects-children-and-references), or a quoted name with no import matches more than one class in the domain's folder.
- A quoted `HasMany`, `HasOne` or `ValueObject` name is a dotted path.
- A `ValueObjectList` call holds the `ValueObject` call. Write a list annotation, such as `list[Address] = field(default_factory=list)`, by hand.
- A line reads the `ValueObject` field without calling it, as in `KIND = ValueObject`, or in an argument that the new field keeps, such as `error_messages`. Use the value object class in its place.
- A class extends the `ValueObject` field. Remove the class, and annotate each field that uses it with the value object class. A module can also hold a star import from outside `protean.fields`, such as `from protean import *`, which can bind `ValueObject` to the base class. When that module does not import `ValueObject` by name, the command leaves out a class that extends the bare name `ValueObject`, and a line that reads it without calling it. Check those by hand.
- A quoted name is an import alias of a class with another name. Protean looks a quoted name up among the class names.
- `HasMany` or `HasOne` names a class that the source does not declare as an entity, or `ValueObject` names a class that the source does not declare as a value object.
- `HasMany` or `HasOne` names an entity with `abstract=True`, or one whose options do not settle `abstract`. The new form holds only a concrete entity.
- The call sets an option that the new field does not take, such as `default` on `HasMany` or `choices` on `ValueObject`.
- The `via` of a `HasMany` or `HasOne` is neither a string literal nor `None`, or the new form refuses the name in it. The new form refuses a name with `__`, the name of the parent object, a name that is not a Python identifier, and the name of an attribute that every entity has, such as `to_dict`. The same rule covers a link name that the pass would write as `via=`, such as `order_code__raw`.
- The `referenced_as` of a `Reference`, or of a link field that the rewrite would delete, is neither a string literal nor `None`.
- The source does not settle the parent's identifier, and a link takes its name from that identifier. One example is a base class from a package other than Protean and the standard library. Others are a base class from a star import of a module outside Protean, and a field that a function of the project returns. An annotation that names a type from outside the project counts as no identifier. A `HasMany` or `HasOne` with `via=`, or a `Reference` with `referenced_as=`, names its own link.
- The call sets no `via`, the parent is abstract or another class extends it, and the link of one of these classes is not its name in snake case followed by `_id`. Each class has its own link name, and one `via=` cannot keep them all.
- Two fields of one parent read the same link of the same child. A field that the pass cannot rewrite counts too, such as one inside an `if` block.
- The child's `Reference` to its parent has a name other than the parent's class name in snake case, or stores its link under a name the parent does not read.
- The link is the child's own identifier.
- The child declares the link or the parent object, and another statement of its class body reads that name, as `other = order_id` does.
- The child's link field stores its value under another name with `referenced_as=`.
- An index of the child names a link field that the rewrite would delete, or the command cannot read `indexes`. The indexes of each project class that extends the child count too. This rule excludes a link field with the name that a query gives the link. That is the link's own name when the new field has no `via=`, when another field of the parent holds the same child, or when the child has another field or attribute named `<parent>_<identifier>`. Otherwise it is the parent's class name in snake case, followed by the parent's identifier, such as `book_isbn`. An index of a class that extends the child still counts when a query gives each link of that class to the parent another name. When no field of the parent holds that class, its link has the name with the identifier. This rule does not count a field of the parent that stands in an `if` block, takes its value from another name or names a class that the command cannot find. It also does not count the attributes of a value object whose class the command cannot find. A field of the child counts only when it stands directly in the class body, outside a block such as `if`. When a class declares a name that it also inherits, only its own declaration counts. A name in `referenced_as` counts only when it is a string literal on a `Reference`. The command moves the `referenced_as` of a field function to a database model, so that name is no attribute of the child. The attributes of a value object count only when a `ValueObject` field or an annotation names its class.
- A statement that the rewrite keeps, such as a method, has the name of the link, the name of the parent object or the name that a query gives the link. The command checks the body of the child and of each project class that the child extends.
- A `Reference` to another aggregate, in one of these class bodies, stores its identifier under one of these three names. A `Reference` counts too when the source does not settle whether it does.
- The source does not settle the parent's identifier, and a name in one of these class bodies starts with the parent's class name in snake case, followed by `_`. The name of the link itself does not count. The name of a field does not count when the field stands directly in the class body. The name of a field in a block such as `if` counts.
- Another statement of the class body reads the name of the `Reference`, as `alias = buyer` does.
- The target's identifier is a `field()` or an `auto()` with an annotation other than `str`, `int` or `UUID`, such as a shared identifier type.
- A `Reference` names a class that the source does not declare as an aggregate. This rule excludes a child entity's `Reference` to its parent.
- A `Reference` on a child entity names a parent that declares no field for the child.
- A child entity takes a `Reference` to its parent from a base class, and no field of the parent holds that base class. The parent's field for the child stays too.
- An entity declares the `Reference` or takes it from a base class, and the command cannot resolve the `part_of` of that entity. An entity with no `part_of` counts too. This rule excludes a `Reference` that the command [deletes](#the-link-of-a-child) because a field of the parent holds the entity.
- The class, or a project class above or below it, already has the name of the new field, or another `Reference` there stores or can store its link under that name. A `Reference` that stays in its old form counts too.
- The name in `referenced_as` is the name of the `Reference` itself, is not a Python identifier, starts with `_`, or is `id` or an attribute that every entity has.
- The name of the new field is a name that a new field statement can use, such as `str`, `date` or `datetime`, a name that the module imports, or a name that another statement of the class body reads.
- An `Index` names a `Reference` to another aggregate, or the command cannot read the `indexes`. A name in `include=` or `where=` counts too. The command reads the indexes of the class that holds the `Reference`, and those of each project class that extends it. It also reads the SQL indexes of their database models.
- A `Reference` to another aggregate sets `choices`, `renamed_from`, or a `default` other than `None`.
- A `Reference` that becomes a `str` has `unique=True`, or its link is a key column of an `Index`. Write `field(max_length=...)` by hand and choose the length.
- The source does not settle the type of the target's identifier.

## Child methods and value objects made from an entity

A child list takes plain list methods. A value object with the fields of an entity is a class that the module declares.

### Child methods

Protean 0.18 gave a class four methods for each `HasMany` field: `add_<field>`, `remove_<field>`, `get_one_from_<field>` and `filter_<field>`. The command rewrites a call to one of them when the source shows the class of the object:

```
# fragment
# Before
class Order(Aggregate):
    items = HasMany("OrderItem")

    def replace(self, sku: str, quantity: int):
        found = self.get_one_from_items(sku=sku)
        self.remove_items(found)
        self.add_items(OrderItem(sku=sku, quantity=quantity))

    def drop(self, first, second):
        self.remove_items([first, second])


# After
class Order(Aggregate):
    items: list["OrderItem"] = field(default_factory=list)

    def replace(self, sku: str, quantity: int):
        found = next((c for c in self.items if c.sku == sku), None)
        if found is None:
            raise ObjectNotFoundError("No linked entities matching criteria found")
        self.items.remove(found)
        self.items.append(OrderItem(sku=sku, quantity=quantity))

    def drop(self, first, second):
        with atomic_change(self):
            self.items.remove(first)
            self.items.remove(second)
```

| Old call                                                      | New code                                                                                                                   |
| ------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| `order.add_items(OrderItem(sku="S1"))`                        | `order.items.append(OrderItem(sku="S1"))`                                                                                  |
| `order.add_items([OrderItem(sku="S1"), OrderItem(sku="S2")])` | `order.items.extend([OrderItem(sku="S1"), OrderItem(sku="S2")])`                                                           |
| `order.add_items([])`                                         | `order.items.clear()`                                                                                                      |
| `order.remove_items(item)` or `order.remove_items([item])`    | `order.items.remove(item)`                                                                                                 |
| `order.remove_items([first, second])`                         | One `order.items.remove(...)` for each child, inside `with atomic_change(order):`                                          |
| `found = order.get_one_from_items(sku="S1")`                  | `found = next((c for c in order.items if c.sku == "S1"), None)`, then an `if` that raises `ObjectNotFoundError` for `None` |
| `order.filter_items(sku="S1", quantity=2)`                    | `[c for c in order.items if c.sku == "S1" and c.quantity == 2]`                                                            |
| `order.filter_items()`                                        | `list(order.items)`                                                                                                        |

The command adds the imports of `atomic_change` and `ObjectNotFoundError` that the new code needs.

The command reads the class of the object from these places:

- `self` in a method of the class
- a parameter or a variable with the class as its annotation
- a name bound to a call of the class, as in `order = Order()`
- `repository_for(Order).get(...)`, bound to a name or used directly. When the source shows that `repository_for` is called on an object that is not a domain, the command leaves the call.

Every binding of a name must give the same class. The child list can come from a base class in the project.

`add_<field>` updated a child that the list already held, and `append` refuses such a child. The command therefore rewrites `add_<field>` only when the source shows that each child is new. The argument, or the name it reads, must be a call of the child class or of a class that extends it. The command does not check the identifier that the call gives the child. When the list already holds a child with that identifier, `append` raises `IncorrectUsageError`.

Earlier code may do these things with the child:

- read or set an attribute, or call a method
- compare it, or test it in a condition
- format it in an f-string
- pass it to `bool`, `hasattr`, `hash`, `id`, `isinstance`, `len`, `print`, `repr`, `str` or `type`
- return it from the function that makes the `add_<field>` call

The command leaves the `add_<field>` call unchanged after any other use, such as code that stores the child, gives it another name, yields it or matches it with `match`. The command also leaves the call unchanged when earlier code passes the object to a method of the child. It looks for the text before `.add_<field>` in the arguments, as in `item.join(order)`. After `mine = order`, the command does not see that `item.join(mine)` passes the same object. The command does not look inside the methods of the child.

An aggregate can list the name of a removed field in [`reserved`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#aggregate). The command rewrites `add_<name>` and `remove_<name>` on `self` for such a name too, on a state-stored aggregate as well as an event-sourced one. It leaves the call alone when the aggregate or a base class defines a method of that name. Replay of an event-sourced aggregate ignores the new call and raises `AttributeError` for the old one. Outside replay, both raise. The command therefore accepts any value as the argument of `add_<name>`, and adds no `atomic_change` around several removals.

Two behaviour findings accompany the rewrite. `CHILD_LOOKUP_RETURNS_FIRST` marks each rewritten `get_one_from_<field>`, which raised `TooManyObjectsError` when several children matched. `CHILD_REMOVE_RAISES_IF_ABSENT` marks each rewritten `remove_<field>` on a declared child list. The list's `remove` raises `ValueError` for a child that the list does not hold, and the old method did nothing. A call for a `reserved` name gets neither finding.

### Child method calls left unchanged

`OLD_CHILD_METHOD` lists each of these calls with the reason and the change to make by hand:

- The source does not show one class for the object. The command lists the call when a class that the module declares or imports, or a class that the object can have, has a child list with the name in the call. It does not list a method such as `add_middleware` when none of these classes has a child list `middleware`.
- The source shows one class for the object, and only a class that extends it has the child list.
- `add_<field>` gets a value that the source does not show to be a new child.
- `add_<field>` gets a child, and earlier code uses that child in a way that the list under [Child methods](#child-methods) does not name. Examples are code that stores the child, gives it another name, yields it or passes it to a function such as `register(item)`.
- `add_<field>` gets a child, and earlier code calls a method on that child with an argument that contains the object, such as `item.join(order)` or `item.join(order.items)`. The method can put the child in the list.
- `add_<field>` gets a child that a loop can add more than once, or a list that names one child twice.
- `add_<field>` or `remove_<field>` gets a keyword argument, an unpacked argument or a number of arguments other than one.
- `remove_<field>` gets an empty list, or a value that the source shows to be a list, such as a slice, a `list(...)` call or a parameter annotated `list[OrderItem]`. A name counts when one of the values that the source gives it is a list. The values include `[item]` in `first, stale = other, [item]`. A value of an attribute, a method or a function counts when its annotation is a list or another collection. The command rewrites the call when the source does not show the type of the value, and the new `remove` raises `ValueError` for a list.
- `remove_<field>` gets several children, and one of these conditions holds:
  - The call is part of a larger statement, shares its line or has parentheses around it.
  - The object is not a plain name, or it is an entity inside an aggregate.
  - A child in the list is something other than a name or a `self` attribute that is no method or property. The command removes a repeated child of these two kinds once. It leaves `order.remove_items([obj.next, obj.next])` unchanged, because each read of `obj.next` can give another child.
  - The call is inside a `with atomic_change(...)` block or a method with `@apply`, which can hold back the invariant checks until it ends.
- `get_one_from_<field>` is anything other than the value of `<name> = ...` on lines of its own.
- `get_one_from_<field>` gives its value to a name that is `global` or `nonlocal`. The old call kept any earlier value of the name when no child matched.
- A `get_one_from_<field>` call is inside a `try` statement, or a `with` block of `suppress` or `raises`, and one of these is true:
  - Another statement in the same scope binds the name too, before or after the call.
  - The source does not show each value that the name takes.
  - The call is inside a loop.
- `get_one_from_<field>` or `filter_<field>` gets a positional argument or `**`, or a value other than a literal, a name or a dotted name such as `command.sku`.
- `get_one_from_<field>` or `filter_<field>` compares a collection field whose declared type names `datetime`, or a type that the command does not know, such as a shared type. In a collection declared to hold `datetime` values, the old methods read a value with no time zone as UTC, and text as a `datetime`. Compare the field with `datetime` objects that have a time zone.
- `get_one_from_<field>` or `filter_<field>` gets a keyword argument, and the text before the method name holds a `:=`.
- `get_one_from_<field>` or `filter_<field>` is called in a class body, or in a block of the class body such as `if`. A call inside a method does not count.
- The rewrite would drop a comment inside the call.
- The module binds `atomic_change`, `ObjectNotFoundError`, `list`, `next` or `iter` to something else, and the new code needs that name.

The command does not see an `atomic_change` block that a caller of the method opens. The `with atomic_change` block that it writes for several removals runs the invariant checks when it ends, also inside the block of the caller.

The command does not find a method that the code passes without a call, as in `map(order.add_items, items)`. Search the code for these uses.

### Value objects made from an entity

The command writes the class that `ValueObjectFromEntity` or `value_object_from_entity()` built from an entity:

```
# fragment
# Before
class OrderItem(Entity, part_of=Order):
    sku: str = field(max_length=20)
    quantity: int = field(min_value=1, default=1)


class PlaceOrder(Command, part_of=Order):
    items = List(content_type=ValueObjectFromEntity(OrderItem))


# After
class OrderItem(Entity, part_of=Order):
    sku: str = field(max_length=20)
    quantity: int = field(min_value=1, default=1)


class OrderItemValueObject(ValueObject):
    id: str | None = None
    sku: str = field(max_length=20)
    quantity: int = field(min_value=1, default=1)


class PlaceOrder(Command, part_of=Order):
    items: list[OrderItemValueObject] = field(default_factory=list)
```

| Old form                                                                                          | New form                                                        |
| ------------------------------------------------------------------------------------------------- | --------------------------------------------------------------- |
| `ValueObjectFromEntity(OrderItem)`                                                                | \`OrderItemValueObject                                          |
| `ValueObjectFromEntity(OrderItem, required=True)`                                                 | `OrderItemValueObject`                                          |
| `List(content_type=ValueObjectFromEntity(OrderItem))` or `List(ValueObjectFromEntity(OrderItem))` | `list[OrderItemValueObject] = field(default_factory=list)`      |
| `Dict(value_type=ValueObjectFromEntity(OrderItem))` or `Dict(ValueObjectFromEntity(OrderItem))`   | `dict[str, OrderItemValueObject] = field(default_factory=dict)` |
| `ItemVO = value_object_from_entity(OrderItem)` at module level                                    | `class ItemVO(ValueObject):` with the fields of `OrderItem`     |

A field gets a class called `<Entity>ValueObject`, above the class that holds the field. The fields of one module that name the same entity share one class. The written class joins the same domain as the class that holds the field. It repeats a `domain=` keyword. When the command adds a `register()` line for the class that holds the field, it adds one for the written class too. Beside a `register()` call that your code already makes, it adds no line, and Protean registers the written class with the class that holds the field.

The written class holds the fields of the entity and of its base classes, in declaration order:

- It leaves out each `Reference`, each private name and each name in `exclude=`. It also leaves out a child's line that the command [deletes](#the-link-of-a-child).
- A `HasMany` field becomes a list of the child's written value object. A `HasOne` field becomes an optional one. The command writes those classes too.
- An identifier or a field with `unique=True` becomes optional, with `None` as its default.
- A field with `auto_now` or `auto_now_add`, or a `timestamp()` field, becomes optional too, and its default becomes `None`.
- A field that becomes optional gets `min_length=1` when the entity's field refused an empty value with no `min_length` of its own. The class then refuses it too.
- An entity with no declared identifier gives the class an optional `id`, with the [identity type](#identity-settings) of the domain. The class gets no `id` when the entity is abstract or sets `auto_add_id_field=False`, or when `exclude=` names `id`.
- An `Auto` or `auto()` field that is not the identifier becomes optional, with `None` as its default. The generated class generated a value for such a field unless the field was unique. The fix of the finding names each field that no longer generates a value.
- A `@computed` method becomes a field with the return type of the method.
- Every other field keeps its type, its default, its `choices`, and its limits on length, value and precision. A custom field keeps its converter and serializer. No other option is copied.

The class that Protean 0.18 generated checked types and `choices`. The written class also checks the entity's limits on length, value and precision, and refuses `""` in a required text field as the entity does. A command with a value outside these limits raises `ValidationError`. The fix of each finding states that the written class checks the limits.

The written class can also refuse an empty value that both the entity and the generated class accepted, such as `""` for `String(default="USD")` or `[]` for a required `List`. The finding `FIELD_REFUSES_EMPTY` at the rewritten line names each such field of the class.

A field with `choices` from an Enum holds the Enum member in the written class. It held the value of the member in the generated class. The finding `FIELD_HOLDS_ENUM_MEMBER` at the rewritten line names each such field.

The command leaves each call of `OrderItem.from_value_object(...)`. After the rewrite, the call raises `ValidationError` when the written class holds `None` for an `auto()` field of the entity that is neither the identifier nor unique. Give the field a value when you build the value object. The generated class filled the field itself.

After the rewrite, a change to the entity's fields needs the same change in the written class. The `protean check` rule [`VALUE_OBJECT_ENTITY_MISMATCH`](https://docs.proteanhq.com/dev/reference/check-rules/value-object-entity-mismatch/index.md) compares the two where a method of a registered element calls `from_value_object()`. For an entity with a `HasMany` or `HasOne` field, the rule reports that field right after the rewrite, because the entity holds child entities and the written class holds value objects. `from_value_object()` converts them.

A field such as `ValueObject(ItemVO)` stays in the run that turns the assignment of `ItemVO` into a class. Run the command a second time to rewrite the field.

### Value objects made from an entity left unchanged

`OLD_VALUE_OBJECT_FROM_ENTITY` lists each of these uses with the reason:

- The command cannot [resolve the class name](#value-objects-children-and-references), or the class is no entity or aggregate in the source.
- The source does not show every base class of the entity, its identifier or the identity type of the domain. An entity that declares no identifier and annotates a field with a `type` alias is one example.
- The command cannot rewrite or read one field of the entity or of a child entity. The reason names the field. Examples are a field inside an `if` block, a `@computed` method with no return type, `Auto(increment=True)`, and an annotation whose shared type sets `unique=True`.
- A field of the entity has a name that the written class needs, such as `field`.
- An entity holds itself through its child entities.
- The module already binds the name of the class to write.
- The class that holds the field, or a function around it, binds that name.
- The command leaves the declaration of the class that holds the field, or a function binds its domain.
- The written class would join another domain than a class that the command writes for the same entity in this module.
- The module binds `ValueObject` to a class other than Protean's, imports it inside an `if` or `try` block, or has a `*` import from `protean.fields`.
- A copied field needs a name that the module binds to something else, binds further down, or cannot import without a cycle.
- A copied field needs a constant with the name of a Python builtin, such as `max`, from another module.
- The written class needs an import that would land below it, because the imports of the module are further down.
- Two written classes need different things of the same name, such as a `LIMIT` from each of two modules. The command writes the first class and leaves the later site.
- The written class needs a name that the rest of the rewrite imports for something else, such as a constant called `datetime` beside a `Date()` field.
- `value_object_from_entity()` is anything other than the value of `<name> = ...` on lines of its own at module level, or another statement binds that name too.
- `name=` differs from the assigned name, or `exclude=` is no literal collection of strings.
- The command cannot read the arguments of the `value_object_from_entity()` call, as in `value_object_from_entity(*args)`.
- The `value_object_from_entity()` call holds a comment inside its parentheses.
- A `List` or `Dict` call holds a `ValueObjectFromEntity` item with options, as in `List(ValueObjectFromEntity(OrderItem, required=True))`.

## Custom types

The first argument of `Custom` becomes the annotation. The function inside `PlainValidator` becomes `converter=`, and the function inside `PlainSerializer` becomes `serializer=`. The pass drops `return_type=`, because Protean reads the stored type from the return annotation of the serializer function.

```
# fragment
# Before
class Product(Aggregate):
    brand = Custom(
        Color,
        validators=[PlainValidator(parse_color)],
        serializers=[PlainSerializer(dump_color, return_type=str)],
        required=True,
    )
    price = Custom(Decimal, precision=5, scale=2)
    origin = Custom(Address)


# After
class Product(Aggregate):
    brand: Color = field(converter=parse_color, serializer=dump_color)
    price: Decimal | None = field(precision=5, scale=2, default=None)
    origin: Address | None = None
```

The other options follow the rules for [field declarations](#field-declarations) and for [identifiers and time roles](#identifiers-and-time-roles). The pass removes the imports of `Custom`, `PlainValidator` and `PlainSerializer` when the module no longer uses them.

The type in the first argument decides what else the pass reports:

| First argument                                                                                                                       | Result                                                                                                                                                                                                                                                                               |
| ------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `int`, `float`, `str`, `bool`, `bytes`, `decimal.Decimal`, `uuid.UUID`, or `date`, `datetime`, `time` or `timedelta` from `datetime` | A plain field. A converter or serializer on it gives `CONVERTER_ON_LEGAL_TYPE`. A `str` field that leaves `sanitize` unset, or sets it to `None`, gets `sanitize=False`, because a `Custom` field never followed the domain's `[field_defaults] sanitize` setting.                   |
| An Enum class of the project                                                                                                         | A field that holds the Enum member. The old field held the member too, except when a default written as the value, such as `default="draft"`, applied. That field held the value, and the new one holds the member. A converter or serializer on it gives `CONVERTER_ON_LEGAL_TYPE`. |
| A value object of the project                                                                                                        | An embedded value object. The finding `CUSTOM_VALUE_OBJECT_EMBEDDED` marks it, except on a command, an event or a query. A converter or serializer on it gives `CONVERTER_ON_LEGAL_TYPE`.                                                                                            |
| Any other class of the project                                                                                                       | A custom type, which needs a converter and a serializer. A missing one gives `CUSTOM_OPTION_MISSING`. The [next section](#custom-fields-left-unchanged) lists the classes whose call stays unchanged, such as an entity or a `TypedDict`.                                            |
| A class that the source does not show, or whose base class comes from another package                                                | Treated as a custom type, even when it is an Enum or a value object. The finding says when to remove `converter=` and `serializer=`. A name from `typing` or `pydantic` stays [unchanged](#custom-fields-left-unchanged).                                                            |
| Another name for a type, such as `Count = int`                                                                                       | The same as the row above.                                                                                                                                                                                                                                                           |

Protean 0.18 never stored the output of the `PlainSerializer`. It wrote a custom type with the type's `to_dict()`, or with its `model_dump()` when it had no `to_dict()`. Without either method, it converted a date, `Decimal` or Enum value, also inside a list, tuple or dict, and wrote any other value unchanged. The new field stores and publishes what the serializer returns, and `SERIALIZER_FORM_CHANGED` marks each such field. Rows and events written before the upgrade keep the old form, so the converter must accept that form too.

Protean calls the converter only with a value that is neither `None` nor an instance of the class. The old field called the `PlainValidator` function with an instance too, and with `None` when the field was required. Move a check of an instance into `validators=[...]`. A required field now refuses `None`, so give it a default when the old function replaced `None` with a value.

The class raises `IncorrectUsageError` until you make the change that one of these findings needs. One case under `CUSTOM_OPTION_MISSING` needs no change:

- `CUSTOM_OPTION_MISSING`: The change depends on the type.

  - For an Enum, a value object or another name for a type such as `int`, remove `converter=` and `serializer=`. A field with neither option needs no change.
  - For a type that no field takes, such as `Url = HttpUrl` or a `TypedDict` from another package, write another type. The class raises with both options too. Declare a value object, or write `str` in place of a Pydantic type.
  - For any other class, add the option that the finding names.

- `CONVERTER_ON_LEGAL_TYPE`: Remove `converter=` and `serializer=`, and check the value with `validators=[...]`.

- `SERIALIZER_RETURN_UNANNOTATED`: The serializer has no return annotation. The serializer is a lambda written in the call or, under the conditions below, a lambda assigned to a module-level name or an undecorated module-level function. Replace a lambda with a function that has a return annotation. Add a return annotation to a function that has none.

  The command reports a serializer passed by name only when all of these conditions hold:

  - An assignment or a `def` at the top level of the module binds the name. A statement inside an `if` or a `try` does not meet this condition.
  - No other statement outside a function or a comprehension binds, annotates or deletes the name. A statement in a class body counts, unless the class is inside a function.
  - No `global` statement in the module declares the name.
  - The class that holds the field does not bind the name, and no function around that class binds it.
  - No module-level `from ... import *` is below the statement that binds the name.
  - The serializer is not an `async def`, a generator function or a lambda with `yield` in its body. The class raises for that reason, with or without a return annotation.
  - The finding `CONVERTER_ON_LEGAL_TYPE` does not cover the field.

  The finding names the annotation to write when the old `return_type=` is a type in the first row of the table, a bare `dict` or `list`, or one of `dict[str, Any]`, `list[Any]`, `list[dict[str, Any]]` and `dict[str, Any] | list[Any]`. For any other `return_type=`, or none, it asks for an annotation that names the stored type. It does the same for a named serializer when a function around the class binds the name in `return_type=`.

No finding reports these errors, which the class raises when it loads:

- A serializer that is decorated or comes from another module has no return annotation.
- A named serializer function has a return annotation that Protean cannot store.
- A serializer has no return annotation, and the source does not show it as a lambda or as a module-level function that one statement binds. Examples are `str`, a `functools.partial` and a second name for a function, such as `dump = to_hex`.
- A bound, such as `min_value`, does not fit the return type of the serializer.
- An Enum has no members, or has values that are not all `str` or all `int`. The command [leaves an Enum unchanged](#custom-fields-left-unchanged) when one of the two Enum rules under [field declarations](#field-declarations) covers it. It rewrites the others, such as an Enum with no members, one that extends another Enum of the project, one with a method that assigns `_value_`, or one whose values come from a call that the rules do not name, such as `float("inf")` or a call of a project function.
- The converter or the serializer is an `async def` or a generator function.
- No field takes the type, and the source does not show it, as with a `TypedDict` from another package. The finding `CUSTOM_OPTION_MISSING` does not name this cause.

No finding reports these errors either:

- A named function from another module needs a second argument, as a Pydantic function that takes `info` does. The call raises `TypeError`. When the field has a default that is neither `None` nor an instance of the class, Protean calls the converter as it creates the class, so the class raises the error.
- A field has a default that is neither `None` nor an instance of the class, and its converter reads a name that the module defines below the class. Protean converts that default when it creates the class, so the module raises `NameError`. Move the name above the class.

### Custom fields left unchanged

The rules for [field declarations](#field-declarations) also apply, such as those on unpacked arguments and on a default that the source does not settle. These rules are specific to `Custom`:

- The call names no type.
- `validators` or `serializers` holds an `AfterValidator`, a `BeforeValidator`, a `WrapValidator` or a `WrapSerializer`. Move its work into the converter or the serializer.
- `validators` holds a second `PlainValidator`, or `serializers` holds a second `PlainSerializer`. Join the two functions into one.
- `validators` holds a `PlainSerializer`, or `serializers` holds a `PlainValidator`. Move it to the other argument.
- A function needs more or fewer arguments than one, such as `lambda v, info: ...`. The command checks a lambda written in the call and an undecorated function of the same module.
- `PlainValidator` has a keyword, `PlainSerializer` has a keyword other than `return_type`, or either one does not pass one function by position.
- `validators` or `serializers` is not a list or tuple literal, unpacks a value with `*`, or holds an entry that the source does not show to be a Pydantic call. Write the entries in the call.
- The first argument is a bare `list`, `tuple`, `set`, `frozenset` or `dict`. Write `list[T]`, `set[T]` or `dict[str, T]` with the item type.
- The first argument is a project class that extends `TypedDict`, or that extends `Protocol` directly and has no `@runtime_checkable`. No field takes one, with or without a converter. Declare a value object.
- The first argument is a name from `typing`, such as `Any`, or a name that the same module assigns with `NewType(...)`. Write a type that a field takes.
- The first argument is a name from `pydantic`, such as `HttpUrl`. No field takes one, with or without a converter. Write a type that a field takes, such as `str`, and check the value with `validators=[...]`.
- The first argument is an Enum that one of the two Enum rules under [field declarations](#field-declarations) covers, such as one with the value `0.5` or one declared as `class Rate(float, Enum)`.
- The first argument is a `Literal`, such as `Literal["web", "phone"]`, or an alias of one. No field takes one. The form to write depends on the values, and `None` does not count as a value:
  - The values are all `str` or all `int`: write that type and list the values in `field(choices=[...])`. A field with no `required=True`, no `identifier=True` and no default also needs `| None` and `default=None`. The same form replaces `Optional[Literal[...]]` and `Literal[...] | None`. A `str` field that is an identifier, is unique or is an index key also needs `max_length`.
  - The values are of any other kind, or the `Literal` is inside a type such as `list[...]` or `Annotated[...]`: write a type that a field takes and check the value with `validators=[...]`.
- The first argument holds no `Literal` and is not a name or a dotted name, such as `list[str]` or `int | None`. Write it as the annotation, with the options in `field(...)`.
- The first argument is an entity. The annotation would make it a child entity stored in a table of its own.
- The first argument is an aggregate. Hold its identifier in a plain field.
- The class body binds the name of the type to a field or another value, as in `date = Custom(date)`. Rename one of the two.
- The call sets an option that `field()` refuses on the type, such as `max_length` on a custom type or `min_value` on `bool`. The same rule covers an option that an embedded value object does not take, such as `max_length`.
- The field holds a custom type, is unique or can be named by an `Index`, and has a serializer. The pass rewrites the call only when the source shows that the serializer returns a scalar type other than `str`, such as `int`. For an undecorated function of the same module, the pass reads the return annotation. For a lambda or any other function, it reads `return_type=`. A `str` key needs a length, and a field with a `serializer` takes no `max_length`. Hold the key in a `str` field of its own.
- The type is given twice, by position and as `python_type=`.
- The call sets `choices`, which `Custom` refuses.
- The call sets `identifier=True` on a type other than `str`, `int` or `uuid.UUID`.
- The call sets `auto_now` or `auto_now_add` together with a converter or a serializer.
- The statement holds a comment, which the rewrite would lose. The finding gives the new statement. A comment after the statement stays, and the pass rewrites the call.
- The call is outside a class field statement, such as in a function that returns `Custom(...)`, in a lambda, or in an `if` block of a class body. Write the new field in each class that declares it.

## Computed fields

The command reports each method with Pydantic's `@computed_field` in an element class, or in a mixin that an element class extends, as `OLD_COMPUTED_FIELD`. It leaves the method unchanged, so the run exits `1` until you replace the decorator. The finding names the replacement: `@computed` from `protean.fields`, or `@property` alone on an event. `@computed` takes no `async def`, so the finding for an async method says to write a plain `def` or to remove the decorator. The command does not report a method nested in another statement of the class body, such as an `if` or `try` block. It does not report a call such as `total = computed_field(property(...))` either. Python raises `IncorrectUsageError` when it creates a class with one of these forms. See [Replace `@computed_field` with `@computed`](https://docs.proteanhq.com/dev/guides/migration/v0-19/#replace-computed_field-with-computed).

## Database models

An element of this release takes no `schema_name` and no `Index.from_sql(...)`, and `field()` takes no `referenced_as`. The command moves `schema_name`, `Index.from_sql(...)` and the `referenced_as` of a field function to a [database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) of the element:

| Old form                                                                     | New form on the database model                                                                      |
| ---------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| `referenced_as="full_name"` in a field function, such as `String(...)`       | `name = sa.Column("full_name")` or `name = "full_name"`, by [adapter](#the-adapter-of-each-element) |
| `schema_name="crm_customers"` on an aggregate, entity or projection          | The same option on the model                                                                        |
| `Index.from_sql(...)` in the `indexes` of an aggregate, entity or projection | The same entry in the `indexes` of the model                                                        |

This domain stores its elements in PostgreSQL:

```
# fragment
# Before
@shop.value_object
class Address:
    city = String(max_length=50, referenced_as="town")


@shop.aggregate(
    schema_name="crm_customers",
    indexes=[
        Index("name"),
        Index.from_sql(
            "postgresql", "CREATE INDEX ix_name ON crm_customers (lower(full_name))"
        ),
    ],
)
class Customer:
    name = String(max_length=50, referenced_as="full_name")
    home = ValueObject(Address)


# After
import sqlalchemy as sa


class Address(ValueObject):
    city: str | None = field(max_length=50, default=None)


class Customer(Aggregate, indexes=[
        Index("name"),
    ]):
    name: str | None = field(max_length=50, default=None)
    home: Address | None = None


class CustomerModel(DatabaseModel, part_of=Customer, schema_name="crm_customers"):
    pass


class CustomerPostgresqlModel(
    DatabaseModel,
    part_of=Customer,
    database_type="postgresql",
    schema_name="crm_customers",
    indexes=[
        Index.from_sql(
            "postgresql", "CREATE INDEX ix_name ON crm_customers (lower(full_name))"
        ),
    ],
):
    home_city = sa.Column("town")
    name = sa.Column("full_name")
```

These rules decide what each model gets:

- **Stored name:** It goes to the model for the element's database, and to each existing model that sets a `database_type`. A stored name equal to the default one is dropped.
- **Stored name in a value object:** Each aggregate, entity and projection that embeds the value object gets `<field>_<attribute>`, such as `home_city`. The value object moves all of its places or none.
- **Stored name on an inherited field:** Each concrete element that inherits the field gets the rename.
- **Table name:** It goes to each existing model that states no `schema_name`. When every existing model sets a `database_type`, or none exists, the command also writes a model with no `database_type`. A model that states its own `schema_name` keeps it.
- **SQL index:** It goes to the model for its dialect when the element has or gains one. Otherwise it goes to the model with no `database_type`. A `mariadb` index goes to a `mysql` model.

The command drops `referenced_as` with no model entry where no database stores the field under that name. These are the fields of commands, events, queries and process managers, and a `ValueObject(...)` call. They are also the fields of a value object that no aggregate, entity or projection holds in a field of its own. The finding for a value object that none of them holds names the folder that the command read. An element stores a `List(...)` or `Dict(...)` of value objects as one value, and it stores a value object nested in another value object as one value. The rules in [Value objects, children and references](#value-objects-children-and-references) cover `referenced_as` on `HasMany`, `HasOne` and `Reference`.

### New and existing models

When the element has a model for the database type, the command adds the text to that model. Otherwise it writes a new model after the element. The new model is called `<Element>Model` with no `database_type`, and `<Element><Adapter>Model` with one, such as `CustomerPostgresqlModel`. A new model with a `database_type` copies the `schema_name` and the matching SQL indexes of the model with none, because Protean reads only the model with the type once it exists.

An event-sourced aggregate gets a model by the same rules, although no database table stores its fields.

A new model states `domain=` or gets a `register()` line where its element does, by the rules in [Where each class gets its domain](#where-each-class-gets-its-domain).

A `register()` call in another module

A module can register an element that another module declares, as a test module does with `test_domain.register(Customer)`. The command adds no line for the new models there. Register each new model beside that call.

### The adapter of each element

| `provider`                               | Rename                          |
| ---------------------------------------- | ------------------------------- |
| `postgresql`, `mysql`, `mssql`, `sqlite` | `name = sa.Column("full_name")` |
| `memory`, `elasticsearch`                | `name = "full_name"`            |

When the module imports the `sqlalchemy` package at module level, outside every block such as `if` or `try`, the command uses the name from that import. A module with `import sqlalchemy` gets `name = sqlalchemy.Column("full_name")`. A module whose only import of the package is in an `if`, `try` or other block at module level keeps the stored name on the field. In every other module, a rename for an SQL database adds `import sqlalchemy as sa`. An import inside a function does not count.

A stored name needs the adapter. A table name or an SQL index moves without it. The command reads the `provider` of the element's `database` from the source. An entity takes the `database` of its aggregate. A `config=` dict literal in the `Domain(...)` call replaces the config file. A project with no config file uses `memory`. The command applies the section that `PROTEAN_ENV` names, and replaces `${VAR}` in `provider` with the value of the variable. Run the command with the environment of the deployment when the config depends on it.

### Stored names, table names and indexes left unchanged

A form that stays gets a finding with the reason and the text to write by hand. The command leaves a stored name in every place when one place cannot take it.

The value is not readable:

- `referenced_as` or `schema_name` is not a string literal, or `indexes` is not a list or tuple literal.
- `indexes` unpacks another list with `*`.
- An entry of `indexes` leads to an `Index.from_sql(...)` call without being one, such as a name bound to the call.
- An entry of `indexes` calls `from_sql` on something other than the `Index` that the module imports from Protean.
- The SQL index names no dialect that Protean supports, or uses a name that the model cannot read.
- The SQL index uses a name whose value can change before Python runs the model, such as a `DDL` constant that the module assigns again after the element.

The command does not know the form of a stored name:

- The `provider`, or the `database_type` of an existing model, is an adapter outside the table.
- The config names no readable provider.
- `config` is not a dict literal, or the `Domain(...)` call unpacks arguments that can hold `config`.
- A variable in `provider` is unset and has no default.
- Another environment section of the config names another provider for the database.
- A statement can change the provider after the `Domain(...)` call, such as `shop.config["databases"]["default"] = {...}` in a test fixture.
- The domains that can hold the element configure the database differently.
- The `database` option is not a string literal.
- The source does not settle the aggregate of an entity.

The element cannot take a model:

- The element is abstract, or the source does not settle whether it is.
- The element is a projection that sets `cache`. A cache takes no database model, so remove the option.
- The element is declared inside another class, or the module binds its name twice.
- The class statement unpacks its options with `**`.
- Another module sets the `schema_name` or `indexes` of the element. That option stays.
- The rewrite leaves the class in its old form, or the class is in a file outside `<path>`.
- The rewritten file of the class fails the [compile check](#forms-the-rewrite-leaves-unchanged).
- A file or folder that the command cannot read or parse can hold a database model of the element.
- The source does not settle which element an existing database model belongs to, as in `part_of=find_element()`.
- The source does not settle whether the application registers an existing database model.
- The source does not show which domain registers the element, or the call that registers it shares its line with other code.

The field cannot lose its stored name:

- The field pass leaves the field call.
- The field is in a file that the command does not write, because the file is outside `<path>` or its rewritten text fails the [compile check](#forms-the-rewrite-leaves-unchanged).
- A `Reference`, `HasMany` or `HasOne` that stays in its old form reads the stored name of the identifier.
- No element that extends the class stores the field, or the value object field that holds it.
- The class declares the field more than once, or an element takes the field from more than one class.
- A file or folder that the command cannot read or parse can use the class.
- The source does not settle which class a value object field names.
- The source uses the value object in a way that can give a field its type, such as `make_field(Address)`. The finding quotes the type of the field, or names the file and line of the use.
- A `ValueObject(...)` call embeds the value object, and the source does not settle which field holds it, as in `prices = [ValueObject(Price)]` at module level.
- A field can take the value object through another name, such as `home = ValueObject(Home)` after `Home = Address`. Write the class itself in the field, then run the command again.
- The database refuses the stored name, such as one that starts with `-`.
- Another field of the element has the same stored name. The command counts each assignment in the class body as a field, except one annotated with `ClassVar`.

A database model of the element cannot take the text:

- The `database_type` of an existing model is not a string literal.
- An existing model is in a file outside `<path>`, stays in its old form, or is in a file whose rewritten text fails the [compile check](#forms-the-rewrite-leaves-unchanged).
- The `schema_name` of the element stays, and a new model needs it.
- The `indexes` of a model that needs a SQL index is not `None`, a list literal or a tuple literal.
- A new model has to copy the `schema_name` of the model with no `database_type`, and that option is not `None` or a string literal.
- A new model has to copy the `indexes` of the model with no `database_type`, and that option is not `None`, a list literal or a tuple literal.
- An entry of those `indexes` is not an `Index.from_sql(...)` call, such as a name.
- A new model has to copy the `indexes` of the model with no `database_type`, and an SQL index there names no dialect that Protean supports.
- The model unpacks its options with `**`, or another module sets them.
- Two models of the element have one database type.
- The model already declares the attribute.
- Every database model already has an attribute with the name of the field.
- Two fields of the element would have one name on the model, such as a `home_city` field and the `city` of an embedded `home`.
- The model with no `database_type`, or a class it extends, sets an attribute or a method that a new model would hide.
- The module already binds the name of the new model, or another new model takes that name.
- The module binds `DatabaseModel`, `Index` or the name it uses for SQLAlchemy, such as `sa`, to something else.
- The module imports `DatabaseModel`, `Index` or `sa` in a module-level block such as `if` or `try`, or below the place of the model.
- A renamed field has the name that the module uses for SQLAlchemy, such as `sa`. The field hides SQLAlchemy in the model.

### Models to review

The command also reports a database model or database class that this release reads differently. These are [behaviour findings](#output), and the source stays as it was:

- A model with no `database_type` that declares `name = sa.Column("full_name")`, `name = mapped_column("full_name")` or `name = "full_name"`.
- A `memory` or `elasticsearch` model that declares `name = "full_name"`. A second run also reports a model that the first run wrote. Keep a line that is meant as a rename.
- A class that lists the 0.18 base class for database adapters as a base and sets no `database_model_class`. See [A database class names its model class](https://docs.proteanhq.com/dev/guides/migration/v0-19/#a-database-class-names-its-model-class).

The command does not list a rename on a model with `abstract=True`.

## Where each class gets its domain

A decorated class states its domain only where the folder rule cannot give one:

| The module                                                                                  | The rewritten decorated class                                         |
| ------------------------------------------------------------------------------------------- | --------------------------------------------------------------------- |
| Sits in the folder of the domain the decorator names                                        | States no domain                                                      |
| Sits outside every domain folder                                                            | States `domain=shop`                                                  |
| Names a domain that any module calls `init(traverse=False)` on                              | States `domain=shop`                                                  |
| Uses a receiver the source does not trace to a domain file, such as a `test_domain` fixture | States no domain, and `test_domain.register(Order)` follows the class |

A `shop.aggregate(Order)` call that is not a decorator keeps a call in the two rows that give `domain=shop`. The class gets the `Aggregate` base and states no domain. The call becomes `shop.register(Order)` in its place. A call on a `test_domain` fixture becomes `test_domain.register(Order)` in the same way. The command deletes the call when the class is abstract, since `register()` refuses an abstract class. The domain's registry held the class before the rewrite, and holds only its concrete subclasses after it.

The command finds the domain files under the project root. The project root is the nearest folder at or above `<path>` that holds `pyproject.toml`. A domain file binds a call of `Domain` at module level, where a module-level import binds `Domain` to Protean's class, as `from protean import Domain` or `import protean` does. A domain's folder is the folder of its domain file, with the subfolders that `domain.init()` reads. A subfolder that holds `domain.toml`, `.domain.toml` or `pyproject.toml` starts another domain's folder. An import such as `from shop.domain import shop` resolves against the project root and its `src/` folder, to a module file or a package's `__init__.py`. The command follows a name that a module imports from another module and binds again, such as `shop` in `from shop.core import shop`. With no `pyproject.toml` at or above `<path>`, the folder of `<path>` is the project root.

The command counts a call of `init(traverse=False)` on a domain when it can trace the name in that call to the domain file. The command traces a name that the module binds to `Domain(...)` at module level, and a name that a module-level import states, as in `from shop.domain import shop`. It also traces a dotted name that starts at an imported module, such as `domain.shop`.

The command also counts a call that passes a domain it can trace this way to a project function, when that function calls `init(traverse=False)` on the parameter. The function can pass the parameter on to another such function. The command follows a function that a module-level `def` declares and that the calling module declares or imports at module level. For a function, a star import counts, and so does an import inside `try`. When several statements bind the name of the function, the command follows each one.

The command does not trace a domain through these names:

- A name that a function binds, as when `main()` runs `from shop.domain import shop` and then calls `shop.init(traverse=False)` or `setup(shop)`
- A name that a star import brings, as in `from shop.domain import *`
- A name that a module imports from another module, when that module gets it from a star import or from an import inside `try`
- A second name for the domain, as in `store = shop`

It does not follow a method, a function that another function imports, or a parameter that the function assigns again, as in `domain = domain or shop`.

When the command does not trace the domain or the function, it takes the domain to own its folder, and deletes the `register()` calls that the folder makes redundant. Import the domain by name at module level before the run, or restore those calls after it.

A call or decorator on a receiver that traces to no domain file is an old form only when the receiver can still name a domain. A name that `import x` binds cannot, as in `atexit.register(Cleanup)`. A name that a module-level statement such as `bus = Bus()` binds can only when one of its words is `domain`. A word is a letter followed by lowercase letters and digits, so `test_domain` and `shopDomain` hold the word and `DOMAIN` does not. The same rule holds for a name that a `from` import brings from a project module that binds it that way, for a dotted name, and for another expression such as `get_domain()`. A function argument such as a `test_domain` fixture can name a domain.

## Forms the rewrite leaves unchanged

The command keeps a `register(Order)` call with no options in a `with pytest.raises(...)` block, because the test expects the call to fail. It lists such a call only when a rule below covers the call.

The command lists each of these forms with the reason, and leaves the source as it was:

- A class that gets options from more than one statement, such as a decorator with options and a `register()` call with options.
- A class that two statements each give an element kind, such as a decorator and a `shop.entity(Order)` call.
- A decorator or call that passes an argument by position, or unpacks its arguments with `*` or `**`.
- A `register()` call with options, or a call such as `shop.aggregate(Order)`, on a class declared in another module.
- A `register()` call, or a call such as `shop.aggregate(Order)`, on a class that this module declares, when another statement or a parameter also binds the name of the class. An example is a class in a `try` block with a fallback in the `except` block. The command still rewrites the call when the class statement is above it, in a block around the call and in the same function, and no other statement binds the name between the two. When the call is in a loop that starts below the class, no statement of that loop may bind the name either. An assignment such as `Order = domain.aggregate(Order)`, which registers the class, does not count as another binding, unless one of its arguments binds the name with `:=`.

The command always leaves the call in these cases:

```
- An argument of the call binds the name with `:=`.
- A function or a class body binds the name through `global` or `nonlocal`.
- A generator expression binds the name with `:=`.
- The call is in a class body that binds the name, or directly in the body of the
  class itself.
```

A star import counts as a binding of the name, because it can bind any name. The command does not count one above the class when the call is in a function and the class is declared at the top level of the module. Check that call by hand when the function runs before the class statement. A `register()` call with no options is listed only in a domain's folder and outside a `with pytest.raises(...)` block.

- A call whose options name a value that the class statement cannot read, such as a name the module binds after the class, or a name local to the function that holds the call.
- A call directly in a class body, when an option reads a name that the class body binds above the call, or that a `:=` in any argument of the call binds. A binding below the call counts in two cases: a loop in the class body holds both, or a function or a type parameter around the class body also has the name. The command also leaves the call when an option reads `__module__`, `__qualname__`, `__firstlineno__`, the `__doc__` of a class that has a docstring, the `__type_params__` of a generic class, or the `__annotations__` of a class whose body has an annotation. A name that a lambda body or a comprehension reads in its own scope does not count, because Python skips the class body there.
- A call whose options read a type parameter of any class or function around the call, when the class statement is outside that class or function. The command also leaves the call when the class statement has a type parameter with the name that an option reads.
- A call whose options read a name that a `global` statement points at the module, when a function around the class statement binds the name, or a function or class around it has a type parameter with that name. The `global` statement is in the class body directly around the call, or in a function that holds the call and not the class statement. A lambda or comprehension skips the `global` of a class body, so its names do not count for that body.
- A call whose options read a name that any function or class body in the module binds through `global` or `nonlocal`, or that a generator expression binds with `:=`. The name can have another value at the call than at the class statement.
- A decorator whose options read a name that is also a type parameter of the class. The decorator reads the value outside the class, and the class statement reads the type parameter.
- A decorator or call that passes `internal`, `auto_generated` or `framework`, such as `test_domain.register(Order, internal=True)`. A class statement has no keyword for them. Drop an argument that is `False`. In 0.19, `register()` raises `TypeError` for each of these arguments.
- A decorator or call that gives a class its element kind or its options, when the command leaves another such statement of the same class.
- A class whose `abstract` option is a constant other than `True` or `False`, such as `abstract=1`. The class statement refuses that value.
- An abstract class when the same module holds a `register()` call on it with no options that the rewrite keeps. The rewrite deletes such a call in the domain's folder, or when it writes `domain=` on the class. `register()` refuses an abstract class, so the kept call would raise. The command does not look for such a call in other modules. Delete a call in another module by hand. The command still rewrites the class when each call that it keeps is in a `with pytest.raises(...)` block.
- A class whose `abstract` option is not a constant, such as `abstract=flag`, or whose class statement unpacks its keywords with `**`, when the rewrite would write a `register()` call for the class. The rewrite writes that call for a decorator on a `test_domain` fixture. It also writes one for a call it keeps, such as `shop.register(Order, abstract=flag)` outside every domain folder. With `abstract=flag`, the command also leaves the class when the same module holds a `register()` call on it with no options that the rewrite keeps.
- A call in a `with pytest.raises(...)` block that gives a class its element kind or its options. The class statement can raise the error before the block starts.
- A `register()` call in a domain's folder on a class whose class statement the command cannot find under the project root. A call with no options in a `with pytest.raises(...)` block is not listed.
- A class in a module that binds the name of the added base, such as `Aggregate`, to a class other than Protean's.
- A decorator, or a `register()` call, that names a domain other than the one whose folder holds the module.
- The classes of a folder where more than one domain file does not call `init(traverse=False)`.
- The classes of a `Domain(...)` whose `root_path` is set to a value other than `__file__` or `None`.
- A class declared inside a function in a domain's folder, whether a decorator, a `register()` call or a call such as `shop.aggregate(Order)` names it. A call inside a function in that folder on a class the module does not declare is left too.
- A `Base*` name reached through an attribute, such as `protean.core.aggregate.BaseAggregate`.
- A file that Python cannot parse.
- A file or folder that the command cannot read.
- The forms of a file whose rewritten text fails the compile check. The command compiles each rewritten file before it writes it. The check fails when Python cannot parse the new text. The check also fails when Python cannot compile the new text and could compile the old text.

When the command cannot write one of the changed files, it exits `2`. It puts back the old text of each file it had written, and the message names the file. The message also names each file whose old text the command could not put back.

## Old forms the command only reports

The fix of each form here needs a choice or a value from you, so the command never writes it. The command can still rewrite the declaration of an old field that `EVENT_SOURCED_FIELD_NOT_APPLIED` lists. You still write the `@apply` assignment.

| Code                              | What it reports                                                                                                                                                                                  | Fix                                                                                                                                                                                                                                                                                                             | Migration guide                                                                                                                                                             |
| --------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `INCREMENT_REMOVED`               | An `Auto(increment=True)` call, or a quoted annotation that is this call. A call passed to another field function is left out.                                                                   | Write `field(default_factory=..., unique=True)` with a function that returns the next number. For an identifier, write `field(identifier=True, default_factory=...)`. Leave out `unique=True` on a value object, an event-sourced aggregate and its entities. The guide says which existing tables need a step. | [`Auto(increment=True)` is removed](https://docs.proteanhq.com/dev/guides/migration/v0-19/#autoincrementtrue-is-removed)                                                    |
| `IDENTIFIER_NEEDS_MAX_LENGTH`     | A [`str` identifier with no length](#identifiers-that-need-a-length)                                                                                                                             | Choose the length and write the call that the finding names, such as `field(identifier=True, max_length=...)`.                                                                                                                                                                                                  | [A key `str` field needs a `max_length`](https://docs.proteanhq.com/dev/guides/migration/v0-19/#a-key-str-field-needs-a-max_length)                                         |
| `DEFAULTS_HOOK_REMOVED`           | A `defaults` method on an aggregate, an entity, a value object or a projection                                                                                                                   | Write a class method that computes the value and passes it to the constructor.                                                                                                                                                                                                                                  | [`defaults` removed](https://docs.proteanhq.com/dev/guides/migration/v0-19/#defaults-removed)                                                                               |
| `POSITIONAL_CONSTRUCTION`         | A positional argument to an aggregate, an entity, a value object, a command, an event, a query, a projection or a process manager, as in `Order({"name": "x"})`, `Order(data)` or `Order(*args)` | Pass keyword arguments, as in `Order(name="x")` or `Order(**data)`.                                                                                                                                                                                                                                             | [Construction takes keyword arguments only](https://docs.proteanhq.com/dev/guides/migration/v0-19/#construction-takes-keyword-arguments-only)                               |
| `FLATTENED_VALUE_OBJECT_NAME`     | A keyword or an attribute that names a value object's field on its owner, as in `Order(shipping_address_city="Pune")` or `order.shipping_address_city`                                           | Pass `shipping_address=Address(...)`, and read `order.shipping_address.city`.                                                                                                                                                                                                                                   | [A value object field takes only a value object](https://docs.proteanhq.com/dev/guides/migration/v0-19/#a-value-object-field-takes-only-a-value-object)                     |
| `DICT_FOR_OBJECT`                 | A dictionary, or a list of dictionaries, for a field that holds one value object, one child entity or a list of child entities, as in `Order(items=[{"sku": "S1"}])`                             | Build the object, as in `Order(items=[OrderItem(sku="S1")])`.                                                                                                                                                                                                                                                   | [A constructor refuses a dict where an object is expected](https://docs.proteanhq.com/dev/guides/migration/v0-19/#a-constructor-refuses-a-dict-where-an-object-is-expected) |
| `STORED_NAME_QUERY_KEY`           | A query key that is a [flattened name or a `referenced_as` name that the query rules read](#which-names-the-rules-read), as in `filter(shipping_address_city="Pune")`                            | Query by the domain name, as in `filter(shipping_address__city="Pune")`.                                                                                                                                                                                                                                        | [Queries and indexes take domain names](https://docs.proteanhq.com/dev/guides/migration/v0-19/#queries-and-indexes-take-domain-names)                                       |
| `ASSOCIATION_NAME_QUERY_KEY`      | A query key that names a `Reference` field, as in `filter(order=order)`                                                                                                                          | Query by the link, as in `filter(order_id=order.id)`.                                                                                                                                                                                                                                                           | [Queries and indexes take domain names](https://docs.proteanhq.com/dev/guides/migration/v0-19/#queries-and-indexes-take-domain-names)                                       |
| `EVENT_SOURCED_FIELD_NOT_APPLIED` | A declared field of an event-sourced aggregate that holds `None` during replay and refuses `None`, such as `owner: str` or a child entity `head: OrderItem`, when no `@apply` method assigns it  | Carry the field on the creation event, and assign it in the `@apply` method of that event.                                                                                                                                                                                                                      | [Carry the field on the creation event](https://docs.proteanhq.com/dev/guides/migration/v0-19/#carry-the-field-on-the-creation-event)                                       |

`EVENT_SOURCED_FIELD_NOT_APPLIED` covers a required field, an identifier, an `auto` field, and a field with a factory other than `list`, `set` or `dict`. It also covers an old field with a filled list, set or dictionary as its default, as in `List(default=["red"])`. The rewrite turns that default into a factory, which Protean does not run during replay. An assignment inside a function nested in the `@apply` method does not count as an assignment by that method. The rule leaves out these fields:

- a field with a constant default that is not the identifier
- an old field that is not the identifier and whose `default=` is an expression that the command cannot read, such as a function call or a name imported from another package
- a `Reference` whose link name the command cannot tell, such as one to a class from another package with no `referenced_as`
- a time field that Protean sets from events
- the `id` that Protean adds to an aggregate with no declared identifier
- a list of child entities, which starts empty
- a `HasOne` field, which accepts `None` even with `required=True`
- a field in the new form whose annotation names a type that the command cannot read, such as a class from another package
- an old field or a `field()` whose call unpacks its options, as in `String(**options)`

It skips an abstract aggregate, and an aggregate with a base class from outside the project and Protean.

### Identifiers that need a length

`IDENTIFIER_NEEDS_MAX_LENGTH` reports a text field with no `max_length`. In the old form, the rule covers these fields:

- the identifier of an aggregate, an entity, or a projection with no `cache` option
- the identifier of a projection with a `cache` option, when it has `unique=True` or is a key column of an `Index`
- an `Identifier()` without `identifier=True` that has `unique=True` or is a key column of an `Index`, and whose `choices`, if set, is a list or tuple literal

The rule does not read an old call in these cases, and the command lists the call as `OLD_FIELD_FUNCTION`:

- The call is outside a class field statement, such as in an `if` block of a class body.
- A quoted annotation holds the call.
- The statement holds more than one field call.
- A conditional import binds the field function.
- The call unpacks arguments, passes too many positional arguments, repeats an argument, or sets both `default=` and a non-`None` `default_factory=`.
- The call sets `identifier=` to a value other than `True`, `False` or `None`.
- The call has `identifier=True`, and the command cannot tell the element kind of the class.
- The command [deletes the line](#the-link-of-a-child), because the parent's field adds the link.

An event-sourced aggregate, its entities and a value object refuse `unique=True` on a field that is not the identifier. The fix leaves the option out when the source shows that the class, or a class that extends it, is one of these.

An old `Auto` or `Identifier` field with `identifier=True` gets no `IDENTIFIER_NEEDS_MAX_LENGTH` finding in each of these cases:

- The field takes a generated value on the `uuid` strategy.
- The identity type of the field is `integer` or `uuid`.
- The command cannot read the identity settings of the field.

In the new form, the rule reads the identifier of an aggregate, an entity, or a projection with no `cache` option. It does not read a field inside a block, such as an `if` block of the class body. It reports two declarations with no `max_length`:

- `field(identifier=True)` on a field annotated `str`
- `auto(identifier=True)` on a field annotated `str`, when the domain sets the `function` identity strategy

The rule follows an alias such as `type OrderId = str`. It does not read a call inside `Annotated[str, ...]`.

### Which names the rules read

A rule reads a class that the project declares as an element, through each import that names it. It reads the fields of the old form and of the form that this command writes.

An aggregate, an entity, a value object, a command, an event, a query, a projection or a process manager can use the flattened name or the stored name of another element for its own field, property, method or link. That name is correct somewhere, so the command reports no use of it. A name on a base class of one of these counts too. A name on any other class, such as a repository method, does not count. The private attributes that Protean gives an aggregate, such as `_version`, count as correct too. The command also reports no query by an association name in two cases. In the first, an element gives that name to a field other than a `Reference`. In the second, the name is the link name of a `Reference`, such as `order_id`.

An assignment of a dictionary to an attribute, as in `order.items = [{"sku": "S1"}]`, gets no finding in two cases. In the first, an element declares a field of that name as a dictionary or as a collection of values other than child entities. In the second, the command cannot read the type of a field of that name.

The query rules do not read the `referenced_as` name of a `ValueObject`, `HasOne`, `HasMany` or `Reference` field. They read the `referenced_as` name of a value object's own field only as a flattened name.

The flattened name of `city` in a field `shipping_address` is `shipping_address_city`, or the `referenced_as` name of `city` when it has one.

The query rules read the keyword names of `filter`, `exclude`, `Q` and `find_by` calls, and the literal names in `order_by` and `only` calls.

The rules do not report these sites:

- a list of dictionaries for a field that holds a list of value objects, such as `list[Address]`
- a tuple of dictionaries, as in `Order(items=({"sku": "S1"},))`
- a dictionary passed to a method, as in `order.add_items({"sku": "S1"})` or `order.items.append({"sku": "S1"})`
- a dictionary in a tuple assignment, as in `order.name, order.address = "x", {}`
- a name in another call, such as `update_all(address_city="Pune")`, `claim(address_city="Pune")` or `F("address_city")`
- a name in an `Index`, such as `Index("address_city")`
- a dictionary held in a variable, as in `Order(shipping_address=payload)`
- a call through `cls(...)` or `type(self)(...)`
- a key inside an unpacked dictionary, as in `Order(**data)` or `filter(**criteria)`
- a class or a field that the source does not settle, such as a class from another package

An aggregate can also set a field through a method that its `@apply` method calls. The rule does not follow that call, so it reports the field.

The source does not show the class of the object in `response.status_code` or the table in `select(orders).order_by("full_name")`. The rules compare the name alone. Two kinds of name give no `FLATTENED_VALUE_OBJECT_NAME` or `STORED_NAME_QUERY_KEY` finding: a name that is [correct somewhere](#which-names-the-rules-read), and a private attribute that Protean gives an aggregate, such as `_version`. Any other name follows these rules:

- An attribute gets a finding when it has the text of a flattened name. A method call such as `response.status_code()` and a name read from an imported module get none. One example of a reported line is `status_code` on an HTTP response, in a project with a value object field `status` that has a field `code`.
- A query key gets a finding when it has the text of a flattened name or of a `referenced_as` name that `STORED_NAME_QUERY_KEY` covers.

The command has no option that hides one of these findings.

The rules read `Reference` fields and `referenced_as` names from old declarations only. Once the command or you replace such a declaration, a later run does not list the queries that use its names. Run `--check` first and save its report.

## Files the command reads

The command reads the `.py` files under `<path>`. It skips the folders that `domain.init()` skips: `__pycache__`, a dot folder such as `.venv`, a folder that holds `pyvenv.cfg`, `alembic.ini` or `script.py.mako`, and a symlinked folder. It also skips `site-packages` and a symlinked file.

## Output

`protean upgrade <path>` prints one `rewrote <file>` line for each file it changes. It then prints one line for each form it leaves unchanged, and a count:

```
rewrote shop/orders.py
rewrote shop/payments.py
shop/refunds.py:6: OLD_DECORATOR Left unchanged: the call passes an argument by position or unpacks its arguments with `*` or `**`. Write each option as a keyword on the class statement of Refund.
2 file(s) rewritten, 1 form(s) left unchanged
```

Behaviour findings follow the left-unchanged lines and precede the summary. The summary counts only forms left unchanged. A behaviour finding does not change the rewrite's exit code. `DEFAULTS_HOOK_REMOVED` and `EVENT_SOURCED_FIELD_NOT_APPLIED` print among the behaviour findings.

`protean upgrade --check <path>` prints one `<file>:<line>: <CODE> <fix>` line for each old form, then `<n> old form(s) found` or `No old forms found.`. A `SYNTAX_ERROR` line carries the parser's message in place of the fix. An `UNREADABLE_PATH` line carries the operating system's message, and the line of a folder gives the folder with no line number. The count includes each `SYNTAX_ERROR` and `UNREADABLE_PATH` line. With `--domain`, the report of the readiness checks follows. A line never wraps, and a fix that spans lines prints on one line. Under `--format json`, each old form is an entry with `level` set to `warning`, `element` set to `<file>:<line>`, the old text in `detail` and the fix in `remediation`. A `SYNTAX_ERROR` entry holds the parser's message in `detail`, and an `UNREADABLE_PATH` entry holds the operating system's message. The readiness findings follow in the same list. A behaviour entry about a rewritten field comes after the `OLD_FIELD_FUNCTION` or `OLD_VALUE_OBJECT_FROM_ENTITY` entry of its statement. `EVENT_SOURCED_FIELD_NOT_APPLIED` comes after every entry with one of these two codes in its file. The text count excludes behaviour findings, and the JSON list includes them. `DEFAULTS_HOOK_REMOVED` has `level` set to `info`, and each other behaviour entry has `warning`.

| Behaviour code                     | Title                                                    | Fix                                                                                                                                                                                                                                                                         |
| ---------------------------------- | -------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `CHILD_LOOKUP_RETURNS_FIRST`       | Lookup returns the first of several matches              | Count the matches first when more than one is an error.                                                                                                                                                                                                                     |
| `CHILD_REMOVE_RAISES_IF_ABSENT`    | Remove raises for a child not in the list                | Check that the list holds the child first when it can be absent.                                                                                                                                                                                                            |
| `FIELD_LENGTH_LIMIT_DROPPED`       | String field loses the limit of 255 characters           | Add `field(max_length=...)` to keep a limit. The stored column keeps 255 until a migration widens it.                                                                                                                                                                       |
| `FIELD_REFUSES_EMPTY`              | Field now refuses an empty value                         | Add `field(min_length=0)` for a field, or use a shared field type with `min_length=0` for an item. The finding names every empty value that the rewritten field newly refuses.                                                                                              |
| `FIELD_HOLDS_ENUM_MEMBER`          | Field now holds the Enum member                          | Compare with the member, or read its `value`. For a rewritten field, also review the member default and each length or sanitize option that the rewrite drops.                                                                                                              |
| `FIELD_NO_LONGER_GENERATED`        | Identifier no longer generates a value                   | Pass the identifier to each new command, event or query.                                                                                                                                                                                                                    |
| `FIELD_HOLDS_UUID`                 | Field now holds a UUID object                            | Check each comparison of the field with text.                                                                                                                                                                                                                               |
| `FIELD_HOLDS_INT`                  | Field now holds an int                                   | Check each comparison of the field with text.                                                                                                                                                                                                                               |
| `FIELD_GENERATOR_CHANGED`          | Field now generates from the domain's identity settings  | Review the code that expects a UUID in text form.                                                                                                                                                                                                                           |
| `FIELD_MAY_HOLD_IDENTITY`          | Field may hold another aggregate's identity              | When it does, annotate the field with that aggregate's identity type.                                                                                                                                                                                                       |
| `FIELD_TIME_FROM_EVENTS`           | Time field now set from events                           | Remove each time value that code passes to the constructor or assigns outside an `@apply` method.                                                                                                                                                                           |
| `FIELD_TIME_NOW_FILLED`            | Time field now filled at construction                    | Review code that expects no time in the field. The finding names a default that the rewrite drops.                                                                                                                                                                          |
| `REFERENCE_ATTRIBUTE_REMOVED`      | Reference attribute and keyword removed                  | Use the new field, which holds the identifier. Declare a shared identifier type to state the aggregate it names.                                                                                                                                                            |
| `CUSTOM_OPTION_MISSING`            | Custom type lacks a converter or a serializer            | Add the option that the finding names. A new serializer that returns what `to_dict()` returns keeps the stored form. On an Enum or a value object from another package, remove `converter=` and `serializer=` instead. Replace a type that [no field takes](#custom-types). |
| `SERIALIZER_RETURN_UNANNOTATED`    | Serializer has no return annotation                      | Replace a lambda, written in the call or assigned to a module-level name, with a function that has the return annotation. Add the annotation to a module-level function that has none.                                                                                      |
| `CONVERTER_ON_LEGAL_TYPE`          | Converter or serializer on a type that needs neither     | Remove `converter=` and `serializer=`, and check the value with `validators=[...]`.                                                                                                                                                                                         |
| `SERIALIZER_FORM_CHANGED`          | Stored value now comes from the serializer               | Make the converter accept the old stored form, or convert the stored values.                                                                                                                                                                                                |
| `CUSTOM_VALUE_OBJECT_EMBEDDED`     | Value object field now stored embedded                   | Move the values from the one column that Protean 0.18 wrote to one column for each field of the value object. On a SQL database, the old column holds a pickled dictionary.                                                                                                 |
| `DEFAULTS_HOOK_REMOVED`            | `defaults` method that Protean no longer calls           | Write a named factory method.                                                                                                                                                                                                                                               |
| `EVENT_SOURCED_FIELD_NOT_APPLIED`  | Field that no event sets on an event-sourced aggregate   | Carry the field on the creation event, and assign it in the `@apply` method of that event.                                                                                                                                                                                  |
| `MODEL_RENAME_NEEDS_DATABASE_TYPE` | Rename declared on a model with no database type         | Set `database_type` on the model.                                                                                                                                                                                                                                           |
| `MODEL_STRING_ATTRIBUTE_RENAMES`   | String attribute on a database model now renames a field | Delete the line when it was not meant as a rename.                                                                                                                                                                                                                          |
| `DATABASE_MODEL_CLASS_MISSING`     | Database class names no model class                      | Set `database_model_class` to the model class of the adapter.                                                                                                                                                                                                               |

When the domain given with `--domain` fails to load, to initialize or to run its checks and the tree holds an old form or a file that does not read or parse, the command prints those lines and a note on stderr, and exits `1`. An old form, or a file Python cannot read or parse, can be the reason the domain fails to load. When the tree holds an old form, the note says whether the command rewrites it, leaves it to you, or does each for some of the forms. When the tree holds none, the note says that Python must be able to read and parse each listed file. With `--opportunities`, the command then runs the [opportunity checks](#a-domain-that-does-not-load) on the files under `<path>`.

| Code                               | Title                                                                                               |
| ---------------------------------- | --------------------------------------------------------------------------------------------------- |
| `OLD_DECORATOR`                    | Element declared with a removed decorator                                                           |
| `OLD_KIND_CALL`                    | Element registered by calling a removed decorator method                                            |
| `OLD_BASE_NAME`                    | Removed `Base*` name in use                                                                         |
| `OLD_REGISTER_OPTIONS`             | Element options passed to `register()`                                                              |
| `OLD_REGISTER_IN_FOLDER`           | Element registered with `register()` inside its domain's folder                                     |
| `OLD_REGISTER_DATABASE_MODEL`      | Database model registered with the removed `register_database_model()`                              |
| `OLD_FIELD_FUNCTION`               | Field declared with a legacy field function                                                         |
| `OLD_FIELD_IMPORT`                 | Removed field name still imported or used                                                           |
| `OLD_COMPUTED_FIELD`               | Computed value declared with Pydantic's `@computed_field`                                           |
| `OLD_CHILD_METHOD`                 | Call to a removed child list method. Protean 0.19 removes the four [child methods](#child-methods). |
| `OLD_VALUE_OBJECT_FROM_ENTITY`     | Value object derived from an entity                                                                 |
| `CHILD_LOOKUP_RETURNS_FIRST`       | Lookup returns the first of several matches                                                         |
| `CHILD_REMOVE_RAISES_IF_ABSENT`    | Remove raises for a child not in the list                                                           |
| `OLD_REFERENCED_AS`                | Stored name declared on a field                                                                     |
| `OLD_ELEMENT_SCHEMA_NAME`          | Table name declared on a domain element                                                             |
| `OLD_ELEMENT_RAW_INDEX`            | Raw SQL index declared on a domain element                                                          |
| `FIELD_LENGTH_LIMIT_DROPPED`       | String field loses the limit of 255 characters                                                      |
| `FIELD_REFUSES_EMPTY`              | Field now refuses an empty value                                                                    |
| `FIELD_HOLDS_ENUM_MEMBER`          | Field now holds the Enum member                                                                     |
| `FIELD_NO_LONGER_GENERATED`        | Identifier no longer generates a value                                                              |
| `FIELD_HOLDS_UUID`                 | Field now holds a UUID object                                                                       |
| `FIELD_HOLDS_INT`                  | Field now holds an int                                                                              |
| `FIELD_GENERATOR_CHANGED`          | Field now generates from the domain's identity settings                                             |
| `FIELD_MAY_HOLD_IDENTITY`          | Field may hold another aggregate's identity                                                         |
| `FIELD_TIME_FROM_EVENTS`           | Time field now set from events                                                                      |
| `FIELD_TIME_NOW_FILLED`            | Time field now filled at construction                                                               |
| `REFERENCE_ATTRIBUTE_REMOVED`      | Reference attribute and keyword removed                                                             |
| `CUSTOM_OPTION_MISSING`            | Custom type lacks a converter or a serializer                                                       |
| `SERIALIZER_RETURN_UNANNOTATED`    | Serializer has no return annotation                                                                 |
| `CONVERTER_ON_LEGAL_TYPE`          | Converter or serializer on a type that needs neither                                                |
| `SERIALIZER_FORM_CHANGED`          | Stored value now comes from the serializer                                                          |
| `CUSTOM_VALUE_OBJECT_EMBEDDED`     | Value object field now stored embedded                                                              |
| `INCREMENT_REMOVED`                | Database-assigned identifier                                                                        |
| `IDENTIFIER_NEEDS_MAX_LENGTH`      | Text identifier with no length                                                                      |
| `DEFAULTS_HOOK_REMOVED`            | `defaults` method that Protean no longer calls                                                      |
| `POSITIONAL_CONSTRUCTION`          | Positional argument to a domain element                                                             |
| `FLATTENED_VALUE_OBJECT_NAME`      | Flattened value object name                                                                         |
| `DICT_FOR_OBJECT`                  | Dict passed for an object                                                                           |
| `STORED_NAME_QUERY_KEY`            | Stored name used as a query key                                                                     |
| `ASSOCIATION_NAME_QUERY_KEY`       | Link queried by its association name                                                                |
| `EVENT_SOURCED_FIELD_NOT_APPLIED`  | Field that no event sets on an event-sourced aggregate                                              |
| `MODEL_RENAME_NEEDS_DATABASE_TYPE` | Rename declared on a model with no database type                                                    |
| `MODEL_STRING_ATTRIBUTE_RENAMES`   | String attribute on a database model now renames a field                                            |
| `DATABASE_MODEL_CLASS_MISSING`     | Database class names no model class                                                                 |
| `SYNTAX_ERROR`                     | File that Python cannot parse                                                                       |
| `UNREADABLE_PATH`                  | File or folder that the command cannot read                                                         |

## Exit codes

| Exit code | Meaning                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| --------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `0`       | Nothing left to change: no old form, no form left unchanged, and only behaviour findings and advisory (`info`) readiness findings.                                                                                                                                                                                                                                                                                                                                                                                                        |
| `1`       | An old form under `--check`, a form the rewrite left unchanged, a `SYNTAX_ERROR` or `UNREADABLE_PATH` line, or a `warning` readiness finding, including `CHECK_FAILED`.                                                                                                                                                                                                                                                                                                                                                                   |
| `2`       | A usage or environment error: a missing path, a path that is neither a folder nor a `.py` file, a file that the rewrite cannot write, an option outside its mode, a bad `--format`, a bad `--pinned-version`, an unknown option, or a domain that fails to load, to initialize or to run outside a single check when the tree holds no old form and every file reads and parses. A check that fails on its own reports `CHECK_FAILED` and exits `1`. The message goes to stderr, and stdout stays empty, including under `--format json`. |

Behaviour findings do not add to either old-form count and do not change the exit code by themselves.

`--format json` prints the findings as a plain JSON list. It does not use the [result envelope](https://docs.proteanhq.com/dev/reference/cli/conventions/#the-result-envelope).

## Readiness checks

The readiness checks run under `--check` with `--domain`. They add up across releases, so the table spans 0.16 to 0.19, and each row names the release of its change. The checks write nothing. For each `OUTBOX_*` finding, the command prints SQL for you to review and run. `TEXT_ID_NEEDS_CONVERSION` prints a link to the SQL in the migration guide.

| Code                            | Level   | Surface | What it reports                                                                                                                                                                                                                                                                  |
| ------------------------------- | ------- | ------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `POOL_DEFAULTS_CHANGED`         | warning | Config  | A PostgreSQL or MSSQL database with `pool_size` unset. 0.16 raised the SQLAlchemy pool defaults to `pool_size=5`, `max_overflow=10`.                                                                                                                                             |
| `HEALTH_PORT_BIND`              | info    | Config  | `protean server` runs a health-check server on port 8080; 0.17 changed its default bind host to loopback (`127.0.0.1`), so probes are no longer reachable off-host unless you set `host = "0.0.0.0"`.                                                                            |
| `ELASTICSEARCH_SERVER_V8`       | warning | Infra   | An Elasticsearch provider; installs now default to the v8 client, which requires an Elasticsearch 8.x server.                                                                                                                                                                    |
| `OUTBOX_NEEDS_ALTER`            | warning | Schema  | A live `outbox` table outside SQLite with a bounded column other than `id` that is not a string, has no length or is longer than its bound; emits the exact backend `ALTER` to apply the new `VARCHAR(N)` bounds.                                                                |
| `NESTED_UNIT_OF_WORK`           | warning | Source  | A `with UnitOfWork()` block opened inside another. After ADR-0027 a nested block of the same domain joins the outer transaction with no savepoints, so a nested rollback rolls back the whole transaction. A nested block of another domain raises `TransactionError` from 0.19. |
| `UNIT_OF_WORK_NESTING_REVIEW`   | info    | Source  | No lexical nesting found, but nesting through a call cannot be seen statically. Reports how many blocks are worth walking.                                                                                                                                                       |
| `IO_INSIDE_UNIT_OF_WORK`        | warning | Source  | An HTTP call, broker publish or email send inside a `with UnitOfWork()` block, which now holds database locks for the length of the call.                                                                                                                                        |
| `TEXT_ID_NEEDS_CONVERSION`      | warning | Schema  | A live `outbox` or `processed_message` table whose `id` column cannot hold a 36-character string, which 0.19 writes there. See [the conversion statements](https://docs.proteanhq.com/dev/guides/migration/v0-19/#convert-the-id-columns).                                       |
| `OUTBOX_TARGET_BROKER_NULLABLE` | warning | Schema  | A live `outbox` table outside SQLite whose `target_broker` still allows NULL. Emits the backfill plus the `SET NOT NULL` for your dialect. Shipped in 0.16.2; reaches `main` in 0.17.                                                                                            |
| `OUTBOX_UNIQUE_INDEX_LEGACY`    | warning | Schema  | A live `outbox` table still carrying the `message_id`-only unique index. Emits the swap to the composite `(message_id, target_broker)` index that the dual-write idempotency guard depends on.                                                                                   |
| `CHECK_FAILED`                  | warning | —       | A check could not complete (e.g. the database was unreachable); the report may be incomplete for that area.                                                                                                                                                                      |

### What the source checks cover

`NESTED_UNIT_OF_WORK`, `UNIT_OF_WORK_NESTING_REVIEW` and `IO_INSIDE_UNIT_OF_WORK` read `with UnitOfWork():` and `async with UnitOfWork():` blocks, where the statement calls `UnitOfWork` by that name. A Unit of Work opened any other way is not seen: through an alias (`from protean import UnitOfWork as U`), through a variable (`uow = UnitOfWork()` and then `with uow:`), or with `uow.start()`. The scan reads the modules in the folders that `Domain.init()` traverses, at every depth.

A clean report leaves three gaps:

- **The Unit of Work the framework opens for you.** A `@handle` method (event handlers, command handlers, projectors and process managers) and a `@use_case` method run inside a Unit of Work that no `with` statement shows. The scan cannot see it. An explicit `with UnitOfWork()` block inside one of these methods is still scanned, and I/O inside it is reported. The block is nested inside the framework's Unit of Work, though, and `NESTED_UNIT_OF_WORK` does not report that. `protean check` has no nesting rule, so neither tool reports this case. Search your handler and `@use_case` methods for `UnitOfWork` by hand.
- **I/O in a method body with no explicit block.** For `@handle` methods, run `protean check`. It reports a method that calls out after its first `repository_for(...)` as [`HANDLER_PERSISTS_AND_CALLS_OUT`](https://docs.proteanhq.com/dev/reference/fitness-functions/#handler-persists-and-calls-out), at `info` level. An `info` finding does not change the exit code unless you set `[lint].level = "info"` (see [`protean check`](https://docs.proteanhq.com/dev/reference/cli/check/#exit-codes)). `protean check` does not read `@use_case` methods, so review those by hand.
- **I/O the rules do not recognise.** Both tools count a call as I/O in two cases. An HTTP verb (`get`, `post`, `send` and the like) counts when it is called on `httpx`, `requests`, `urllib`, `urllib3`, `aiohttp` or `smtplib`, or on a name imported from one of them. A call named `publish`, `send_email`, `sendmail`, `send_message` or `urlopen` also counts. `upgrade --check` counts it on any receiver. `protean check` counts it only when the call resolves to an imported name. It therefore misses a call on an object held on `self` or in a local variable. It also leaves out a call that resolves to the registered name of a domain element, such as an event named `publish`. A method with another name on an injected port or adapter (`self.gateway.charge()`) is not flagged, and neither is a call into a client library outside that list, such as `stripe` or `boto3`.

## Generated SQL

For `OUTBOX_NEEDS_ALTER`, the command introspects the live table and emits the `ALTER` tailored to the connected database, for example on PostgreSQL:

```
ALTER TABLE outbox
  ALTER COLUMN message_id TYPE varchar(255),
  ALTER COLUMN status TYPE varchar(32),
  ...
```

Review the output, confirm no existing value exceeds the new bounds, then run it. Protean never applies the migration for you: schema changes are an adapter/operator concern (see [ADR-0004](https://docs.proteanhq.com/dev/adr/0004-release-workflow-and-breaking-change-policy/index.md)).

See the [v0.16 migration guide](https://docs.proteanhq.com/dev/guides/migration/v0-16/index.md) for the full upgrade notes.

## Opportunities: what you hand-roll that the framework now ships

The checks above report what needs attention when you move *up* a release. `--opportunities` reports the other direction: capability the framework has already shipped that your domain still appears to hand-roll. A codebase written against an older Protean keeps its hand-rolled queue table, its custom middleware, its raw SQL, long after the framework caught up, because nobody goes back to re-check. This mode names those spots.

```
protean upgrade --check . --opportunities --domain=my_app
protean upgrade --check . --opportunities --domain=my_app --pinned-version=0.15
protean upgrade --check . --opportunities --domain=my_app --format=json
```

Every detector is **deterministic**, so it gives the same findings every run. It reads your source and matches on its structure: imports, call shapes, and the literal choices in a field. The raw-SQL detector is import-gated: `text` is matched only when it comes from `sqlalchemy`. The middleware detector matches a `BaseHTTPMiddleware` subclass or a `dispatch` method. It also matches an `add_middleware` call that names something outside the framework's own middlewares and the standard Starlette and FastAPI ones. The queue-status detector reads a call assigned to `state` or to a name that holds `status`, such as `order_status`, and needs at least two queue-vocabulary choices before it fires. Detector findings are advisory (`info`) and do not change the exit code. The one exception is `CHECK_FAILED`: if a detector cannot complete, that is a `warning`, and any warning exits `1`.

### A domain that does not load

An old form can keep the domain from loading. The detectors then read the `.py` files under `<path>`, and each site has the path of its file, such as `src/my_app/orders.py:12`. The report comes after the old forms. The `sanitize` default comes from a config file, and a `config=` argument on `Domain(...)` has no effect on the report.

The command searches for the config file from the folder of the module that `--domain` names, and from the folder itself when `--domain` names a package. When the package imports the domain from another folder, such as `shop/core/`, pass the module that defines the domain, as in `--domain shop.core.domain`. The report then uses `shop/core/domain.toml`.

### The pinned version

Each detector declares the release its capability arrived in. A finding is reported only when that release is at or below the *pinned* version, i.e. you already have the capability installed but still hand-roll it. The pinned version defaults to the installed Protean. `--pinned-version` overrides it, so you can ask "what has arrived since the release this code was written against". Pinning below a capability's release suppresses that capability's finding, because you do not own it yet.

`--pinned-version` takes `MAJOR.MINOR` with an optional patch and an optional release tag: `0.16`, `0.16.3`, `0.16.0rc1`, `0.16.0.dev1`. Anything else exits `2`, so a typo does not silently read as some other version.

### Detectors

| Code                                    | Level   | Capability (release)               | What it finds                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| --------------------------------------- | ------- | ---------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `OPPORTUNITY_QUERY_API`                 | info    | Query API (0.16.0)                 | Raw `sqlalchemy.text(...)` SQL sites. The query API (`Q(field__isnull=)`, `F()`, `QuerySet.count()`, `.only()`, `.all(with_total=False)`, dispatched through `@domain.query_handler` and `domain.dispatch()`) covers most of what raw SQL is reached for. The `text` name is import-gated to `sqlalchemy`, so an unrelated `text(` call is not flagged.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `OPPORTUNITY_DOMAIN_CONTEXT_MIDDLEWARE` | info    | `DomainContextMiddleware` (0.15.0) | A custom ASGI middleware: a `BaseHTTPMiddleware` subclass, a class with `async def dispatch(self, request, call_next)`, or an `app.add_middleware(...)` of a class the framework does not ship. `DomainContextMiddleware` wires domain context plus correlation-id propagation, and registering it (or a standard Starlette/FastAPI middleware like `CORSMiddleware` or `GZipMiddleware`) is not flagged.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `OPPORTUNITY_OUTBOX`                    | info    | Outbox (0.14.0)                    | A status/state field whose choices cycle through queue states (pending / processing / done / failed). That is usually a hand-rolled work queue the outbox (retry, backoff, DLQ) now covers. The match needs a queue-like choice set, so a plain `status` with business choices does not fire.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `SANITIZE_DEFAULT_CHANGED`              | info    | Sanitize default flip (0.18.0)     | A `String`/`Text` field that leaves `sanitize` unset, either by not passing it or by passing `None`, and therefore relied on the pre-0.18 default of `sanitize=True`. Every site is listed by `module:line` so the finding works as a migration checklist. Not flagged: a field that declares `sanitize` by keyword or positionally (`Text(True)`), a field with a real `choices=` value (never sanitized), a container content spec (`List(String(...))`, never sanitized), a `String`/`Text` that is not Protean's, and a field whose arguments hide behind a splat (`String(**opts)`). The whole finding is suppressed when the domain sets `[field_defaults] sanitize = true`, which opts every unset field back into the old behaviour. A rewritten field gives no finding, so run the detector before `protean upgrade` rewrites the fields. See [the migration guide](https://docs.proteanhq.com/dev/guides/migration/v0-18/#string-and-text-no-longer-sanitize-by-default). |
| `CHECK_FAILED`                          | warning | n/a                                | A detector could not complete; the report may be incomplete for that area.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |

### Where the line is

This mode ships only deterministic detectors, so the report gives the same verdict every run. Most of them report a capability the domain hand-rolls that the framework now ships. `SANITIZE_DEFAULT_CHANGED` is the exception: it reports a behaviour change, the 0.18.0 sanitize-default flip, whose effect is silent at runtime. It works the same way, a deterministic source scan gated on the release. Protean's open-source release leaves out advice that needs judgment ("this orchestration is really a process manager"). Under the open-core model, that advice belongs to the commercial Domain Assessment, whose findings are not deterministic.

A warning exit is easier to hit from 0.17

`NESTED_UNIT_OF_WORK` and `IO_INSIDE_UNIT_OF_WORK` are both warnings, and both read your source rather than your config. A domain that exited `0` on 0.16 can exit non-zero on 0.17 with nothing changed. On 0.17 and 0.18 a warning exits `2`. From 0.19 a warning exits `1` and a failed run exits `2`. See [`upgrade --check` exits 1 for warnings and 2 for errors](https://docs.proteanhq.com/dev/guides/migration/v0-19/#upgrade-check-exits-1-for-warnings-and-2-for-errors). See [the 0.17 migration guide](https://docs.proteanhq.com/dev/guides/migration/v0-17/#the-unit-of-work-is-a-real-transaction) for what the two findings mean.
