# `protean upgrade`

`protean upgrade <path>` rewrites the old forms in the `.py` files under `<path>` as the forms of this release, in place. An old form is one of these:

- an element decorator, such as `@domain.aggregate`
- a call of an element decorator method, such as `domain.aggregate(Order)`
- a `register()` call that passes element options, or that sits in its domain's folder
- a `register_database_model()` call
- a `Base*` name, such as `BaseAggregate`
- a field declared with `String`, `Text`, `Integer`, `Float`, `Decimal`, `Boolean`, `Date`, `DateTime`, `Status`, `List`, `Dict`, `Auto` or `Identifier`

The command reads the source and imports none of it, so it runs on code that no longer loads.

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
- **`register()` with options:** the options move to the class statement of a class in the same module. The command deletes the call when the class sits in its domain's folder, and keeps `shop.register(Order)` outside every folder. A decorator without options and one `register()` call with options merge into one class statement.
- **`register()` without options:** inside the domain's folder the command deletes the call when the class is declared in the same module. It also deletes the call when an import names the class and the module that declares the class sits in the same domain's folder. The command follows a name that the imported module imports from another module.
- **Renamed options:** `is_event_sourced=` becomes `event_sourced=`. When both are given, `event_sourced=` wins.
- **`Base*` names:** each `Base*` name becomes the name `protean` exports, such as `Aggregate` for `BaseAggregate`, in class headers and in every other use in the module, such as `isinstance(message, Command)`. A use inside a function that binds the old name, such as a parameter called `BaseAggregate`, stays as it was. When a function around a use binds the new name, such as a parameter called `Command`, the module imports the new name under the old one, as in `from protean import Command as BaseCommand`, and keeps each use. It does the same when the scope of the import, or a class inside that scope, binds the old name a second time.
- **Imports:** the added bases join the module's `from protean import ...` line, or a new one. A new line goes before the first import outside the standard library. With no such import, it follows the last import or the module docstring, after a blank line. In a module with neither, it opens the module, followed by the blank lines that ruff's formatter puts after an import. An import of a `Base*` name from any `protean` submodule, such as `protean.core.aggregate`, moves to `from protean import ...`. The command deletes a module-level `from` import of the domain object when the module it names binds the domain with `Domain(...)`, the rewrite removed the last use of the name, and the module's `__all__` does not list it. An import of a name that the module re-exports from another module stays.
- **The `ValueObject` field:** in a module where the rewrite adds the `ValueObject` base, an import of the `ValueObject` field from `protean.fields` or `protean.fields.embedded` becomes an import of `ValueObjectField`, so the name `ValueObject` stays free for the base.

The command keeps every other line byte for byte, with these exceptions:

- It removes the blank lines before a deleted call when a blank line or the end of the file follows the call.
- It writes `pass` in place of a deleted call that is the only statement in its block, or that shares its line with other code.
- It writes the class name in place of a deleted call whose result the module assigns to another name, such as `Order2 = shop.aggregate(Order)`.
- It puts blank lines before an added `register()` line: two at module level and one in an indented block, such as a function body.

## Field declarations

The field pass rewrites a call that a module imports from `protean.fields`, `protean.fields.basic`, `protean.fields.simple` or `protean.fields.containers`. It recognizes an alias and a call through the imported `protean.fields` module. A same-named class of your application does not match, and neither does a name that the class body binds again.

The call must assign one name directly in a class body. The pass accepts an assignment, an annotated assignment, or a call used as the annotation:

```
class Order(Aggregate):
    name: str = field(max_length=50)
    count: int = 0
    tags: list[str] = field(default_factory=list)
```

The annotation maps `String` and `Text` to `str`, `Integer` to `int`, `Float` to `float`, `Decimal` to `decimal.Decimal`, `Boolean` to `bool`, `Date` to `datetime.date`, and `DateTime` to `datetime.datetime`. `Status(E)` and an Enum passed to `choices=` use the Enum as the annotation. `List()` becomes `list[Any]`, and `Dict()` becomes `dict[str, Any] | list[Any]`. A typed `List` uses its item type. `List(content_type=dict)`, `List(content_type=Dict)`, and `List(content_type=Dict())` become `list[dict[str, Any]]`.

A required field has no default. An optional scalar with no default gets `| None` and a `None` default, unless it is an identifier, an `auto()` field or a `timestamp()` field. An optional `List` or `Dict` gets a `list` or `dict` factory. A call with both `required=True` and a default keeps the default. A required text field with a `None` default gets `min_length=1`, so it keeps refusing `""`. A literal stays a value default. A mutable display, a lambda, a builtin type, a function or class in the module, and a recognized `datetime` or `uuid` callable become factories. A named default counts only when one unconditional module-level statement binds the name and no other module-level, class-body or `global` statement binds it. A named mutable display also needs every read of the name to be a `default=`. An Enum name and a named `indexes` value follow the same binding rule, and the class body must not bind the Enum name. A named `indexes` list or set also needs every read of the name to be an `indexes` value. A default that the source cannot sort stays unchanged, and the fix names both `default=` and `default_factory=`.

Positional arguments become their parameter names. Other options keep their source order, and the default or factory comes last. A tuple of `choices` becomes a list. `pickled` on `List` goes away. `error_messages` renames `invalid` to `type` and `invalid_choice` to `choices`. An optional text field with no `min_length` gets `min_length=0` when its default is `""`, a module constant that holds `""`, or the `str` factory.

The pass adds `field`, `auto` or `timestamp` from `protean.fields` only when a statement needs it. It reuses an existing import of the same function, including an alias. It removes each field-function import that has no use left and that `__all__` does not export. Standard types reuse the module's unconditional `datetime`, `decimal`, `typing` and `uuid` bindings that no module-level or class-body name rebinds, or the pass adds the needed import. Comments and line endings outside a rewritten statement stay as they were.

`OLD_FIELD_FUNCTION` shows the exact new statement. The pass leaves the call unchanged and explains the manual fix in these cases:

- The call sits outside a class field statement, where it needs a shared field type.
- The statement holds more than one field call.
- A conditional import binds the field function.
- The call unpacks arguments, passes too many positional arguments, repeats an argument, or declares both `default=` and a non-`None` `default_factory=`.
- The call uses `referenced_as`.
- The call uses an option that `field()` does not declare. The rules in [Identifiers and time roles](#identifiers-and-time-roles) cover `auto_now` and `auto_now_add`, and cover `increment`, `identity_strategy`, `identity_type` and `identity_function` on `Auto`.
- A `Decimal` call sets only one of `precision` and `scale`. Protean 0.19 [needs both or neither](https://docs.proteanhq.com/dev/reference/migration/v0-19/#a-decimal-field-declares-precision-and-scale-together). Add the missing one, then run the command again.
- The `required` value is not one of the constants `True`, `False` and `None`.
- A `List` call declares `Status` as its item type. The call needs a shared field type.
- Another item type has options or has no supported annotation. A value object, an association, a custom field, or `List(content_type=list)` needs a shared field type.
- A `Dict` call declares `value_type`. Choose `dict[str, Any]` or a shared value-object type by hand.
- The source cannot resolve an Enum or sort a default.
- A required `String`, `Text` or `Identifier` has the default `""`, which the old field refuses. Remove `default=` or `required=True`.
- `error_messages` is not a readable dictionary with string-literal keys, or a key has no check on the rewritten field.
- A `String`, a `Text`, or an `Identifier` without `identifier=True` has no maximum, and it has `unique=True`, appears in an `Index`, or has an `indexes` value the pass cannot read. Add `field(max_length=..., unique=True)` after choosing the length. The same rule covers an `Auto` without `identifier=True` on a `string` domain, which takes `auto(max_length=..., unique=True)`.
- Another binding in the class body, a function around the class or the module already owns the name the new statement would need for `field()`, `auto()` or `timestamp()`.
- The class, a function around it or the module rebinds a builtin name that the new statement needs, such as `str` or `list`.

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

The command reads `event_sourced` and `cache` from the class statement, a decorator, or a call such as `domain.register(Order, event_sourced=True)` in any module it reads. A value that is not a constant counts as set. So does an option that `**options` can hold. A class does not take these options from its base class.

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

The section that `PROTEAN_ENV` names applies in a dictionary and in a config file. In a config file, the command replaces `${VAR}` in the two identity values only. When such a variable is unset and has no default, the run stops with an error before it writes a file.

### Identifiers and time fields left unchanged

- The module does not state the element kind of a class with `Auto(identifier=True)` or `Identifier(identifier=True)`.
- The command cannot read the identity settings. `config=` is not a dictionary with literal identity values, the config file is not valid, a value is not one Protean defines, or the domains of one folder disagree. A domain that owns no folder passes a `config=` whose identity settings differ from the config file, or unpacks `*args` or `**options` that may hold a `config`.
- `Auto` sets `increment=True`. Write `field(default_factory=..., unique=True)`, or `field(identifier=True, default_factory=...)` for an identifier.
- `identity_strategy` or `identity_type` on the call is not a string literal equal to the domain's setting.
- An identifier has a constant default, a `None` default, or a default the pass cannot sort.
- An identifier sets `init=False`, and the new form is a `field()` with no factory. Nothing would set its value.
- `Auto()` without `identifier=True` has a default.
- `Auto()` without `identifier=True` sets `identity_function` on a domain with the `function` strategy. Write `field(default_factory=...)` with the function.
- A function makes the `str` value of an `Auto` or `Identifier` with `identifier=True` on an aggregate, an entity or a projection. The function is the identifier's own, or the domain's under the `function` strategy.
- `identity_function` is a string on a domain with the `function` strategy.
- A `String` or `Text` with `identifier=True` has no `max_length`, on an aggregate, an entity, a projection or a class of unknown kind. On another kind, the pass leaves the call only when it also has `unique=True`, appears in an `Index`, or has an `indexes` value the pass cannot read.
- An `Auto`, or an `Identifier` with `identifier=True`, sets an option that the domain's identity type refuses. Every type refuses `precision`, `scale` and `transitions`. `str` and `uuid.UUID` refuse `min_value`, `max_value`, `greater_than` and `less_than`. `int` and `uuid.UUID` refuse `max_length`, `min_length`, `pattern` and `sanitize`.
- An `Auto`, or an `Identifier` with `identifier=True`, sets `choices` on an `integer` or `uuid` domain.
- An `Auto` or `Identifier` with `identifier=True` sets `choices` with no `max_length`, on an aggregate, an entity or a projection. Add `max_length=`.
- An identifier or an `Auto` sets `choices` to an Enum.
- A `Date`, `DateTime`, `Float`, `Decimal` or `Boolean` sets `identifier=True`. An identifier is `str`, `int` or `uuid.UUID`.
- A call with `auto_now` or `auto_now_add` sets an option that `timestamp()` refuses: `max_length`, `min_length`, `pattern`, `sanitize`, `min_value`, `max_value`, `greater_than`, `less_than`, `precision`, `scale` or `transitions`.
- A value object declares `Auto()`, or an `Auto` or `Identifier` with `identifier=True`.
- A call sets both `auto_now` and `auto_now_add`, or sets one on a field that holds no time.
- A `List`, `Dict` or `Status` sets `identifier=True`.
- The value of `identifier`, `increment`, `auto_now` or `auto_now_add` is not one of the constants `True`, `False` and `None`.

## Where each class gets its domain

A decorated class states its domain only where the folder rule cannot give one:

| The module                                                                                  | The rewritten decorated class                                         |
| ------------------------------------------------------------------------------------------- | --------------------------------------------------------------------- |
| Sits in the folder of the domain the decorator names                                        | States no domain                                                      |
| Sits outside every domain folder                                                            | States `domain=shop`                                                  |
| Names a domain that any module calls `init(traverse=False)` on                              | States `domain=shop`                                                  |
| Uses a receiver the source does not trace to a domain file, such as a `test_domain` fixture | States no domain, and `test_domain.register(Order)` follows the class |

A `shop.aggregate(Order)` call that is not a decorator keeps a call in the two rows that give `domain=shop`. The class gets the `Aggregate` base and states no domain. The call becomes `shop.register(Order)` in its place. A call on a `test_domain` fixture becomes `test_domain.register(Order)` in the same way.

The command finds the domain files under the project root. The project root is the nearest folder at or above `<path>` that holds `pyproject.toml`. A domain file binds a call of `Domain` at module level, where a module-level import binds `Domain` to Protean's class, as `from protean import Domain` or `import protean` does. A domain's folder is the folder of its domain file, with the subfolders that `domain.init()` reads. A subfolder that holds `domain.toml`, `.domain.toml` or `pyproject.toml` starts another domain's folder. An import such as `from shop.domain import shop` resolves against the project root and its `src/` folder, to a module file or a package's `__init__.py`. The command follows a name that a module imports from another module and binds again, such as `shop` in `from shop.core import shop`. With no `pyproject.toml` at or above `<path>`, the folder of `<path>` is the project root.

A call or decorator on a receiver that traces to no domain file is an old form only when the receiver can still name a domain. A name that `import x` binds cannot, as in `atexit.register(Cleanup)`. A name that a module-level statement such as `bus = Bus()` binds can only when one of its words is `domain`. A word is a letter followed by lowercase letters and digits, so `test_domain` and `shopDomain` hold the word and `DOMAIN` does not. The same rule holds for a name that a `from` import brings from a project module that binds it that way, for a dotted name, and for another expression such as `get_domain()`. A function argument such as a `test_domain` fixture can name a domain.

## Forms the rewrite leaves unchanged

The command lists each of these forms with the reason, and leaves the source as it was:

- A class that gets options from more than one statement, such as a decorator with options and a `register()` call with options.
- A class that two statements each give an element kind, such as a decorator and a `shop.entity(Order)` call.
- A decorator or call that passes an argument by position, or unpacks its arguments with `*` or `**`.
- A `register()` call with options, or a call such as `shop.aggregate(Order)`, on a class declared in another module.
- A call whose options name a value that the class statement cannot read, such as a name the module binds after the class, or a name local to the function that holds the call.
- A class under a `test_domain` fixture decorator whose `abstract` option is not a constant, such as `abstract=flag`. With a true constant such as `abstract=True`, the command adds no `register()` line, since `register()` refuses an abstract class.
- A `register()` call in a domain's folder on a class whose class statement the command cannot find under the project root.
- A class in a module that binds the name of the added base, such as `Aggregate`, to a class other than Protean's.
- A decorator, or a `register()` call, that names a domain other than the one whose folder holds the module.
- The classes of a folder where more than one domain file does not call `init(traverse=False)`.
- The classes of a `Domain(...)` whose `root_path` is set to a value other than `__file__` or `None`.
- A class declared inside a function in a domain's folder, whether a decorator, a `register()` call or a call such as `shop.aggregate(Order)` names it. A call inside a function in that folder on a class the module does not declare is left too.
- A `Base*` name reached through an attribute, such as `protean.core.aggregate.BaseAggregate`.
- A file that Python cannot parse.
- A file or folder that the command cannot read.
- The forms of a file whose rewritten text Python could not parse. The command checks each rewritten file before it writes it.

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

Behaviour findings follow the left-unchanged lines and precede the summary. The summary counts only forms left unchanged. A behaviour finding does not change the rewrite's exit code.

`protean upgrade --check <path>` prints one `<file>:<line>: <CODE> <fix>` line for each old form, then `<n> old form(s) found` or `No old forms found.`. A `SYNTAX_ERROR` line carries the parser's message in place of the fix. An `UNREADABLE_PATH` line carries the operating system's message, and the line of a folder gives the folder with no line number. The count includes each `SYNTAX_ERROR` and `UNREADABLE_PATH` line. With `--domain`, the report of the readiness checks follows. A line never wraps, and a fix that spans lines prints on one line. Under `--format json`, each old form is an entry with `level` set to `warning`, `element` set to `<file>:<line>`, the old text in `detail` and the fix in `remediation`. A `SYNTAX_ERROR` entry holds the parser's message in `detail`, and an `UNREADABLE_PATH` entry holds the operating system's message. The readiness findings follow in the same list. Each behaviour entry follows the `OLD_FIELD_FUNCTION` entry of its statement. The text count excludes behaviour findings, and the JSON list includes them with `level` set to `warning`.

| Behaviour code               | Title                                                   | Fix                                                                                                                                                                            |
| ---------------------------- | ------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `FIELD_LENGTH_LIMIT_DROPPED` | String field loses the limit of 255 characters          | Add `field(max_length=...)` to keep a limit. The stored column keeps 255 until a migration widens it.                                                                          |
| `FIELD_REFUSES_EMPTY`        | Field now refuses an empty value                        | Add `field(min_length=0)` for a field, or use a shared field type with `min_length=0` for an item. The finding names every empty value that the rewritten field newly refuses. |
| `FIELD_HOLDS_ENUM_MEMBER`    | Field now holds the Enum member                         | Review the member default and each length or sanitize option that the rewrite drops.                                                                                           |
| `FIELD_NO_LONGER_GENERATED`  | Identifier no longer generates a value                  | Pass the identifier to each new command, event or query.                                                                                                                       |
| `FIELD_HOLDS_UUID`           | Field now holds a UUID object                           | Check each comparison of the field with text.                                                                                                                                  |
| `FIELD_HOLDS_INT`            | Field now holds an int                                  | Check each comparison of the field with text.                                                                                                                                  |
| `FIELD_GENERATOR_CHANGED`    | Field now generates from the domain's identity settings | Review the code that expects a UUID in text form.                                                                                                                              |
| `FIELD_MAY_HOLD_IDENTITY`    | Field may hold another aggregate's identity             | When it does, annotate the field with that aggregate's identity type.                                                                                                          |
| `FIELD_TIME_FROM_EVENTS`     | Time field now set from events                          | Remove each time value that code passes to the constructor or assigns outside an `@apply` method.                                                                              |
| `FIELD_TIME_NOW_FILLED`      | Time field now filled at construction                   | Review code that expects no time in the field. The finding names a default that the rewrite drops.                                                                             |

When the domain given with `--domain` fails to load, to initialize or to run its checks and the tree holds an old form or a file that does not read or parse, the command prints those lines and a note on stderr, and exits `1`. An old form, or a file Python cannot read or parse, can be the reason the domain fails to load.

| Code                          | Title                                                                  |
| ----------------------------- | ---------------------------------------------------------------------- |
| `OLD_DECORATOR`               | Element declared with a removed decorator                              |
| `OLD_KIND_CALL`               | Element registered by calling a removed decorator method               |
| `OLD_BASE_NAME`               | Removed `Base*` name in use                                            |
| `OLD_REGISTER_OPTIONS`        | Element options passed to `register()`                                 |
| `OLD_REGISTER_IN_FOLDER`      | Element registered with `register()` inside its domain's folder        |
| `OLD_REGISTER_DATABASE_MODEL` | Database model registered with the removed `register_database_model()` |
| `OLD_FIELD_FUNCTION`          | Field declared with a legacy field function                            |
| `FIELD_LENGTH_LIMIT_DROPPED`  | String field loses the limit of 255 characters                         |
| `FIELD_REFUSES_EMPTY`         | Field now refuses an empty value                                       |
| `FIELD_HOLDS_ENUM_MEMBER`     | Field now holds the Enum member                                        |
| `FIELD_NO_LONGER_GENERATED`   | Identifier no longer generates a value                                 |
| `FIELD_HOLDS_UUID`            | Field now holds a UUID object                                          |
| `FIELD_HOLDS_INT`             | Field now holds an int                                                 |
| `FIELD_GENERATOR_CHANGED`     | Field now generates from the domain's identity settings                |
| `FIELD_MAY_HOLD_IDENTITY`     | Field may hold another aggregate's identity                            |
| `FIELD_TIME_FROM_EVENTS`      | Time field now set from events                                         |
| `FIELD_TIME_NOW_FILLED`       | Time field now filled at construction                                  |
| `SYNTAX_ERROR`                | File that Python cannot parse                                          |
| `UNREADABLE_PATH`             | File or folder that the command cannot read                            |

## Exit codes

| Exit code | Meaning                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| --------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `0`       | Nothing left to change: no old form, no form left unchanged, and only advisory (`info`) readiness findings.                                                                                                                                                                                                                                                                                                                                                                                         |
| `1`       | An old form under `--check`, a form the rewrite left unchanged, a `SYNTAX_ERROR` or `UNREADABLE_PATH` line, or a `warning` readiness finding, including `CHECK_FAILED`.                                                                                                                                                                                                                                                                                                                             |
| `2`       | A usage or environment error: a missing path, a path that is neither a folder nor a `.py` file, an option outside its mode, a bad `--format`, a bad `--pinned-version`, an unknown option, or a domain that fails to load, to initialize or to run outside a single check when the tree holds no old form and every file reads and parses. A check that fails on its own reports `CHECK_FAILED` and exits `1`. The message goes to stderr, and stdout stays empty, including under `--format json`. |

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
| `TEXT_ID_NEEDS_CONVERSION`      | warning | Schema  | A live `outbox` or `processed_message` table whose `id` column cannot hold a 36-character string, which 0.19 writes there. See [the conversion statements](https://docs.proteanhq.com/dev/reference/migration/v0-19/#convert-the-id-columns).                                    |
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

See the [v0.16 migration guide](https://docs.proteanhq.com/dev/reference/migration/v0-16/index.md) for the full upgrade notes.

## Opportunities: what you hand-roll that the framework now ships

The checks above report what needs attention when you move *up* a release. `--opportunities` reports the other direction: capability the framework has already shipped that your domain still appears to hand-roll. A codebase written against an older Protean keeps its hand-rolled queue table, its custom middleware, its raw SQL, long after the framework caught up, because nobody goes back to re-check. This mode names those spots.

```
protean upgrade --check . --opportunities --domain=my_app
protean upgrade --check . --opportunities --domain=my_app --pinned-version=0.15
protean upgrade --check . --opportunities --domain=my_app --format=json
```

Every detector is **deterministic**, so it gives the same findings every run. It reads your source and matches on its structure: imports, call shapes, and the literal choices in a field. The raw-SQL detector is import-gated: `text` is matched only when it comes from `sqlalchemy`. The middleware detector matches a `BaseHTTPMiddleware` subclass or a `dispatch` method. It also matches an `add_middleware` call that names something outside the framework's own middlewares and the standard Starlette and FastAPI ones. The queue-status detector reads a call assigned to `state` or to a name that holds `status`, such as `order_status`, and needs at least two queue-vocabulary choices before it fires. Detector findings are advisory (`info`) and do not change the exit code. The one exception is `CHECK_FAILED`: if a detector cannot complete, that is a `warning`, and any warning exits `1`.

### The pinned version

Each detector declares the release its capability arrived in. A finding is reported only when that release is at or below the *pinned* version, i.e. you already have the capability installed but still hand-roll it. The pinned version defaults to the installed Protean. `--pinned-version` overrides it, so you can ask "what has arrived since the release this code was written against". Pinning below a capability's release suppresses that capability's finding, because you do not own it yet.

`--pinned-version` takes `MAJOR.MINOR` with an optional patch and an optional release tag: `0.16`, `0.16.3`, `0.16.0rc1`, `0.16.0.dev1`. Anything else exits `2`, so a typo does not silently read as some other version.

### Detectors

| Code                                    | Level   | Capability (release)               | What it finds                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| --------------------------------------- | ------- | ---------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `OPPORTUNITY_QUERY_API`                 | info    | Query API (0.16.0)                 | Raw `sqlalchemy.text(...)` SQL sites. The query API (`Q(field__isnull=)`, `F()`, `QuerySet.count()`, `.only()`, `.all(with_total=False)`, dispatched through `@domain.query_handler` and `domain.dispatch()`) covers most of what raw SQL is reached for. The `text` name is import-gated to `sqlalchemy`, so an unrelated `text(` call is not flagged.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `OPPORTUNITY_DOMAIN_CONTEXT_MIDDLEWARE` | info    | `DomainContextMiddleware` (0.15.0) | A custom ASGI middleware: a `BaseHTTPMiddleware` subclass, a class with `async def dispatch(self, request, call_next)`, or an `app.add_middleware(...)` of a class the framework does not ship. `DomainContextMiddleware` wires domain context plus correlation-id propagation, and registering it (or a standard Starlette/FastAPI middleware like `CORSMiddleware` or `GZipMiddleware`) is not flagged.                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `OPPORTUNITY_OUTBOX`                    | info    | Outbox (0.14.0)                    | A status/state field whose choices cycle through queue states (pending / processing / done / failed). That is usually a hand-rolled work queue the outbox (retry, backoff, DLQ) now covers. The match needs a queue-like choice set, so a plain `status` with business choices does not fire.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `SANITIZE_DEFAULT_CHANGED`              | info    | Sanitize default flip (0.18.0)     | A `String`/`Text` field that leaves `sanitize` unset, either by not passing it or by passing `None`, and therefore relied on the pre-0.18 default of `sanitize=True`. Every site is listed by `module:line` so the finding works as a migration checklist. Not flagged: a field that declares `sanitize` by keyword or positionally (`Text(True)`), a field with a real `choices=` value (never sanitized), a container content spec (`List(String(...))`, never sanitized), a `String`/`Text` that is not Protean's, and a field whose arguments hide behind a splat (`String(**opts)`). The whole finding is suppressed when the domain sets `[field_defaults] sanitize = true`, which opts every unset field back into the old behaviour. See [the migration guide](https://docs.proteanhq.com/dev/reference/migration/v0-18/#string-and-text-no-longer-sanitize-by-default). |
| `CHECK_FAILED`                          | warning | n/a                                | A detector could not complete; the report may be incomplete for that area.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |

### Where the line is

This mode ships only deterministic detectors, so the report gives the same verdict every run. Most of them report a capability the domain hand-rolls that the framework now ships. `SANITIZE_DEFAULT_CHANGED` is the exception: it reports a behaviour change, the 0.18.0 sanitize-default flip, whose effect is silent at runtime. It works the same way, a deterministic source scan gated on the release. Protean's open-source release leaves out advice that needs judgment ("this orchestration is really a process manager"). Under the open-core model, that advice belongs to the commercial Domain Assessment, whose findings are not deterministic.

A warning exit is easier to hit from 0.17

`NESTED_UNIT_OF_WORK` and `IO_INSIDE_UNIT_OF_WORK` are both warnings, and both read your source rather than your config. A domain that exited `0` on 0.16 can exit non-zero on 0.17 with nothing changed. On 0.17 and 0.18 a warning exits `2`. From 0.19 a warning exits `1` and a failed run exits `2`. See [`upgrade --check` exits 1 for warnings and 2 for errors](https://docs.proteanhq.com/dev/reference/migration/v0-19/#upgrade-check-exits-1-for-warnings-and-2-for-errors). See [the 0.17 migration guide](https://docs.proteanhq.com/dev/reference/migration/v0-17/#the-unit-of-work-is-a-real-transaction) for what the two findings mean.
