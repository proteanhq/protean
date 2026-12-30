# Register elements

DDD CQRS ES

Each domain element is a class statement on the base class of its kind. `domain.init()` registers each class in the domain's folder.

## With a class statement

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class User(Aggregate):
    first_name: str | None = field(max_length=50, default=None)
    last_name: str | None = field(max_length=50, default=None)
    age: int | None = None
```

The [element bases](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/index.md) reference lists the base of every element kind.

## Passing additional options

Each element takes options as class keywords. The options depend on the element kind.

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class User(Aggregate, stream_category="account"):
    first_name: str | None = field(max_length=50, default=None)
    last_name: str | None = field(max_length=50, default=None)
    age: int | None = None
```

In the above example, the `User` aggregate's default stream category **`user`** is customized to **`account`**.

The [element bases](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#bases-and-their-class-keywords) reference lists the class keywords of each element kind.

## By folder

`domain.init()` registers each element class in the domain's folder, including a class with no `domain=`. The domain's folder is the folder that holds the domain file, with every subfolder at any depth.

```
shop/
├── domain.py        # shop = Domain()
├── orders/
│   └── order.py     # class Order(Aggregate)
└── billing/
    ├── domain.toml
    ├── domain.py    # billing = Domain()
    └── invoice.py   # class Invoice(Aggregate)
```

Here `shop.init()` registers `Order`. A subfolder that holds a `domain.toml`, `.domain.toml` or `pyproject.toml` file starts another domain's folder, so `Invoice` belongs to `billing` alone.

The traversal skips `__pycache__`, every folder whose name starts with a dot, every folder that holds `pyvenv.cfg` and every symlinked folder. It also skips a migrations folder, which holds `alembic.ini` or `script.py.mako`. A class in a skipped folder lies outside every domain's folder for each rule in the list below. The `ConfigurationError` check at the end of `init()` leaves the class alone when the skipped folder lies below the domain file's folder.

A folder belongs to one domain. When a second domain calls `init()` on a folder that overlaps a folder another live domain holds, `init()` raises `IncorrectUsageError` and names the first domain. `domain.close()` releases the folder. `init(traverse=False)` claims no folder, so you register each class with `domain=` or `register()`.

These rules apply once a domain holds its folder:

- A class in the folder that names another domain raises `IncorrectUsageError`. It names the domain through `domain=`, a parent class, or a class it passes as `part_of`, `projector_for` or `event_type`. A parent class or a linked class declared with `domain=` names that domain. One that another live domain holds names that domain, unless it is a value object or an event. The message names both domains. A class that a domain registered passes no domain on, so this check only refuses.
- `init()` raises `IncorrectUsageError` for a class in the folder that another live domain registered, unless it is a value object with no `part_of`.
- After `init()`, a class statement in the folder raises `IncorrectUsageError`. This covers a class inside a function and a class in a module that first loads after `init()`. An abstract class and a class that names the folder's domain are exempt. Declare element classes at module level, in modules that `init()` imports.
- A class that you register with `register()` after `init()` waits for the next `init()`. Until then, building it raises `IncorrectUsageError`. A handler or subscriber of that kind raises it when it receives a message.
- Building a concrete aggregate, entity, value object, command, event, query, projection, process manager, domain service or application service that no domain holds raises `IncorrectUsageError`. Rebuilding an event-sourced aggregate from its events raises it too. The message lists the folders that live domains hold. A shared value object and an event mapped with `register_external_event()` build with no domain.
- A class statement with `abstract=True` registers the class in no domain. Use one as a base that subclasses share.

Domains share only value objects and events. A value object outside every domain's folder with no `part_of` serves each domain whose elements name its class in a field. Each of those domains registers it at `init()`. An event with no `part_of` needs a mapping from `register_external_event()`. Without one, `init()` raises `IncorrectUsageError` for such an event in the domain's folder. When a domain's traversal first imports an unmapped event or any other concrete class with no domain, `init()` checks the class's module. A module outside every domain's folder makes `init()` raise `ConfigurationError`. Give a base class that two domains share `abstract=True`, so the check leaves it alone. A module below the domain file's folder never makes `init()` raise, even in a skipped folder.

## One live domain per class

A class belongs to one live domain at a time. A domain is live from its first registration until `domain.close()`. A registration on a closed domain makes it live again. When a second domain registers a class that a live domain holds, `register()` raises `IncorrectUsageError`:

```
`Order` is registered in domain `Shop`, so domain `Billing` cannot register it.
A class belongs to one live domain at a time. Close domain `Shop` first.
```

`register()` and the folder traversal both raise it. A shared value object is exempt: each live domain whose elements name it in a field registers it. A value object declared with `part_of` is not exempt.

`domain.close()` releases every class the domain holds. Each class gets back the options, fields and field states it had before registration. A shared value object that another live domain also registered passes to that domain, and the last of them to close restores it. A message class loses its type string, unless another live domain still holds the class or maps it with `register_external_event()`. Another domain can then register the class, and that domain gives it its own stream category, type string and handler keys.

Calling `init()` or `check()` again on a closed domain registers its classes again, and so does a new registration on it. When another live domain holds one of them by then, the call raises `IncorrectUsageError` and names that domain. The domain then stays closed.

Every live domain that holds or maps an event gives it one type string. When `register_external_event()` names a type string that differs from the one the holding domain sets, it raises `IncorrectUsageError`. When the mapping comes first, the holding domain's `init()` raises it.

One domain gives an event one type string. A second `register_external_event()` call with another string raises `IncorrectUsageError`. A mapping of an event the domain registers must name the type string the domain sets for it. With another string, the mapping raises when the domain already registered the event. When the mapping comes first, the domain's `init()` raises. A refused `register_external_event()` call changes nothing, and a closed domain stays closed.

One type string names one class in a domain. A `register_external_event()` call raises `IncorrectUsageError` when the domain mapped another class under the call's type string. It also raises when the string is any version of the type string of an event or command the domain holds, or of a fact event or process manager transition event the domain generates. An upcaster can read an older version of the string as that class. When the mapping comes before the domain registers the class, the domain's `init()` raises.

A test suite that builds a domain for each test closes that domain after the test. The next test's domain can then register the same module-level classes.

## Reloading a domain's modules

Reloading domain modules in one process is not advised. Restart the process to load an edited file. In a notebook, where a restart is costly, close the domain and reload every module of the domain, each module after the ones it imports:

```
# fragment
domain.close()
for name in ("shop.domain", "shop.product", "shop.model"):
    importlib.reload(sys.modules[name])

domain = sys.modules["shop.domain"].domain
domain.init()
```

`init()` leaves out the classes of the earlier load and emits a `RuntimeWarning`. The warning names the reloaded modules, and each class that the latest load no longer has. `init()` raises `IncorrectUsageError` when a module in the folder was not reloaded and still refers to an old class:

```
`ProductModel` refers to `Product` from an earlier load of `shop.product`.
Reload `shop.model` too, or restart the process.
```

It raises too when such a module holds the old domain object and that domain is closed. It also raises when such a module holds a module from the earlier load that holds an old class or the closed old domain. That module can be the module of the file that creates the domain, a module that imports the domain, or their package. `init()` follows such a module into each module from the earlier load that it holds. It also raises when the domain that calls `init()` holds an old class.

`init()` does not detect one file that two module names load at the same time, such as `shop.product` and `product`. The classes of both loads register. It also does not detect a function that uses an old class or the old domain when its module was reloaded before the module it imports. `init()` reads only the top-level names of a module, so it does not detect an old object that a module keeps in a dictionary or a list.

## Explicit registration

A class statement with `domain=` registers the class when Python runs it. Use `domain=` for a class outside the domain's folder:

```
from protean import Aggregate
from protean.domain import Domain
from protean.fields import field

domain = Domain()


class User(Aggregate, domain=domain, stream_category="account"):
    first_name: str | None = field(max_length=50, default=None)
    last_name: str | None = field(max_length=50, default=None)
    age: int | None = None
```

`domain.register(cls)` registers a class declared with no domain. A library's tests declare their classes at module level and register them in a per-test domain with `register()`. Pass `register()` the class alone. The class keeps the options of its class statement. The [testing guide](https://docs.proteanhq.com/dev/guides/testing/index.md) shows both test paths.

See the [object model](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/index.md) for details on base classes and registration.
