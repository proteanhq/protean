# ADR-0051: Declare an element with a class statement that names its base

**Status:** Accepted

> Amended December 2026, see the amendment to decision 1.

**Date:** December 2026

## Context

Before this decision, an application declared a domain element with a
decorator method on the domain object, or with `domain.register(cls, **options)`:

```python
from protean.fields import HasMany, String

from shop.domain import shop


@shop.aggregate(stream_category="orders")
class Order:
    customer: String(required=True)
    items = HasMany("LineItem")
```

- The decorator built a new class when the author's class did not subclass
  the kind's base. The new class had only the base, so the bases the author
  listed were dropped, a mixin among them. Protean rebound the `super()` cells
  of the methods to the new class. The registry held a class the author never
  wrote.
- A type checker saw a decorated class as a subclass of its base only through
  the mypy plugin (ADR-0047). pyright loads no plugins, so it saw neither the
  base's methods nor a wrong option.
- Every element module imported the domain object to reach the decorator.
- An intermediate base got an added `id` when Python created it. The decorator
  set `abstract` later. An aggregate under that base that declared its own
  identifier then raised.
- Registration wrote domain values on the class. `register()` on a class that
  another domain held overwrote those values, so the first domain's events went
  to the second domain's stream
  ([#2446](https://github.com/proteanhq/protean/issues/2446)). A handler class
  kept the first domain's map of message types, so it never ran for the second
  domain's messages
  ([#2445](https://github.com/proteanhq/protean/issues/2445)). Neither case
  raised an error.
- The element bases were not exported from `protean`, and the stable surface
  page named the decorator as the supported way to declare an element.
- Protean ignored an inner `Meta` class with no error, so its options were
  lost. The project template and the slice scaffold generated one.

Most code written against Protean is written by AI. Each error that guides the
author counts: a type checker's report, an error at class creation, at domain
init and at run time, and the text of each message.

The reference frameworks are Pydantic v2, attrs, dataclasses and SQLAlchemy
2.0. Pydantic and SQLAlchemy declare a model by subclassing a base, and attrs
and dataclasses use a decorator. SQLAlchemy is the one framework with a
registry. A class names its registry through a declarative base. SQLAlchemy
maps the class when its class statement runs, and raises when a second
registry maps it.

## Decision

1. **An element is a class statement that subclasses its kind's base, and its
   options are class keywords.**

    ```python
    from protean import Aggregate, field


    class Order(Aggregate, stream_category="orders"):
        customer: str = field(max_length=100)
    ```

    *Amended (December 2026, #2991): `field` is exported by `protean.fields`,
    and `protean` does not export it. The example's import is
    `from protean import Aggregate` and `from protean.fields import field`.*

    - Every element kind takes this form, the handlers, services, repositories,
      database models, subscribers and upcasters included.
    - Every public option of a kind is a class keyword with the same name and
      meaning.
    - Each kind gets the same added fields as in the decorator form.
    - A parametrized generic class, such as `Query[OrderSummary]`, registers in
      no domain. Pydantic builds it in the caller's module, and only the class
      that subclasses it is an element.

    The class in the registry is the class the author wrote, with its own bases.
    A domain expert reads one statement that names the kind and the options.

2. **The bases are imported from `protean` under their kind's name, and the
   `Base*` names are removed.**

    - The bases are `Aggregate`, `Entity`, `ValueObject`, `Command`, `Event`,
      `Query`, `Projection`, `ProcessManager`, `CommandHandler`,
      `EventHandler`, `QueryHandler`, `Projector`, `DomainService`,
      `ApplicationService`, `Repository`, `EventSourcedRepository`,
      `DatabaseModel`, `Subscriber` and `Upcaster`.
    - The stable surface convention that kept the bases out of `protean` is
      reversed.
    - `ValueObject` names the base only. ADR-0050 removes the embedded value
      object field of the same name from `protean.fields`.

    An author subclasses the name the docs use for the kind.

3. **A class inside a domain's folder belongs to that domain, and
   `domain.init()` assigns it.**

    - A domain's folder is the folder of its domain file and every subfolder at
      any depth. A subfolder that holds its own `domain.toml`, `.domain.toml`
      or `pyproject.toml` starts another domain's folder. A folder that the
      traversal skips, such as a virtual environment, a hidden folder or
      `__pycache__`, is outside the domain's folder.
    - `domain.init()` imports every module in the folder, and assigns each class
      it finds there to the domain.
    - Inside a domain's folder a class states no domain:
      `class Order(Aggregate):`. The docs, the scaffolds and `protean upgrade`
      write this form.
    - `init()` creates every class declared at module level in the folder. A
      class statement that runs in the folder after `init()`, as one inside a
      function does, raises. The message says that the domain has initialised
      and that element classes are declared at module level.
    - A `domain=` that names another domain, a `part_of` class in another
      domain, or a concrete parent class in another domain raises.
    - `init()` raises for a class in its folder that another domain holds, and
      the error names that domain.
    - A second domain on a folder that another domain holds raises at its
      `init()`, and the error names the first domain.
    - `init()` leaves out a class whose module file was loaded again after the
      class was created, as `importlib.reload()` does, and emits one
      `RuntimeWarning` that names the modules. `init()` raises when the domain
      still holds a class of the earlier load, or when a module in the folder
      that was not reloaded refers to such a class, to the closed earlier
      domain object, or to a module of the earlier load that holds either.
      The message says what to reload.
    - `init()` never imports the file that created the domain, because that
      file has already run.

    Django, outside the four reference frameworks, uses the same rule: it
    assigns a model to the installed application whose package holds its
    module. A `domain=` that overrides the folder would give a class two
    sources for its domain. With the folder rule, an element module no longer
    imports the domain object. Django also warns when a model's module is loaded
    again. A module that was not reloaded can keep the old classes, and Protean
    raises for one that does.

4. **A class outside every domain's folder gets its domain from `domain=`, its
   base class or its `part_of` class, or from `domain.register(cls)`.**

    - `domain=` takes a `Domain` object. A name string raises at class creation.
    - `domain=` on an abstract base passes the domain to its subclasses.
    - When two of `domain=`, the base class and the `part_of` class name
      different domains, the class raises at class creation.
    - A `part_of` written as a string gives no domain at class creation. Outside
      every domain's folder such a class also needs `domain=` or
      `register(cls)`.
    - `domain.register(cls)` registers a class that has no domain yet, before or
      after `init()`. It takes no options, because the class statement holds
      them, and it raises for a class that has a domain.
    - A class registered after `init()` waits for the next `init()`. Building
      it or dispatching to it before then raises, and the message names
      `init()`.
    - A domain started with `init(traverse=False)` or with no folder claims no
      folder and no class. Its classes use `domain=`, a `part_of` class or
      `register(cls)`.
    - At the end of `init()`, a concrete class with no domain raises when the
      domain's traversal created it. A value object with no `part_of` and a
      class the domain mapped with `register_external_event()` are exempt.
    - Building a concrete class that no domain holds raises "not registered in a
      domain", and the message names the domain's folder and `register(cls)`.
      Two kinds build with no domain: a value object outside every domain's
      folder with no `part_of`, and an event class that a live domain mapped
      with `register_external_event()`.

    These paths serve a test domain and a domain started with
    `init(traverse=False)`. Outside every domain's folder, application code
    declares only value objects and events (decision 16). The end-of-`init()`
    check covers only the classes the domain's traversal created, because a
    process can hold several domains. One domain's `init()` can end while
    another domain's classes still wait for theirs.

5. **Every kind takes `abstract=True`.** An abstract class registers in no
   domain, gets no added `id`, passes its domain to its subclasses and is exempt
   from the end-of-`init()` check. `register(cls)` on an abstract class raises.
   The generation-gap base of ADR-0035 is written with `abstract=True`. Protean
   reads the keyword at class creation, before it adds an `id`, so a subclass
   may declare its own identifier.

6. **A subclass of a concrete element registers beside its parent, in the
   parent's domain.** `class SpecialOrder(Order):` gives two aggregates. A
   subclass of a concrete aggregate that inherits a child entity or a child
   list raises at
   `init()`, and the message names an abstract base as the way to share fields.
   All four reference frameworks allow a subclass of a concrete class. A child
   entity or a child list targets entities of its own aggregate's cluster, and
   the subclass is another cluster.

7. **A class belongs to one live domain at a time.**

    - Registering a class that a live domain holds raises, and the error names
      that domain.
    - A domain is live from its first registration until `domain.close()`.
    - `domain.close()` releases the domain's classes and its folder, and resets
      every value registration wrote on the classes, so another domain can
      register them. A value object that another live domain also registered
      passes to that domain.
    - `init()` after `close()` holds the domain's classes and its folder again.
    - A value object outside every domain's folder with no `part_of` serves every
      domain whose elements name its class in a field. A string reference does
      not name it, because a string carries no module. Each such domain
      registers it at `init()`. Code can build it when no domain has registered it.

    Registration writes domain values on the class, and a class shared by two
    live domains sends one domain's messages to the other with no error.
    SQLAlchemy refuses a second registry for a class in the same way. A value
    object has no stream and no handler map, and registration writes nothing
    domain-specific on it.

8. **A test that declares its own classes registers them in a per-test domain
   with `register(cls)`, and the test fixture closes the domain at
   teardown.** Protean's own suite works this way, and so do the tests of a
   library built on Protean. A test module declares each class at module
   level, with its options as class keywords, in the class statement an
   application writes. A test that needs one class with two option sets
   declares two classes. Each test starts with an empty registry and empty
   adapters. An application's tests declare no classes. They use
   `DomainFixture` on the application's domain, which runs `init()` once and
   resets the stored data after each test.

   A per-test fixture gives each test control over its own domain.

9. **An event from another domain is mapped with
   `domain.register_external_event(cls, type_string)`, and `init()` skips a
   class with no `part_of` that the domain mapped that way before `init()`.**

    - A consumer maps its own copy of the event class. A consumer domain in
      the same code base maps the producer's class.
    - A mapped class with a `part_of` registers as usual. One domain gives a
      class one type string. A mapping of such a class names the string the
      domain sets for it. With another string, `register_external_event()`
      raises when the domain already registered the class. When the mapping
      comes first, `init()` raises.
    - Every live domain that maps or holds one class uses one type string for
      it. A domain that maps a class another live domain holds uses that
      domain's type string, and two domains that map a class no domain holds
      use the same string. A different string raises at the second mapping or
      at the holder's `init()`, whichever runs second, and the error names both
      domains. The mapping sets the type string on the class itself, so with
      two strings one domain's handlers would never run.
    - An event with no `part_of` and no mapping raises at `init()`, and the
      message names `part_of` and `register_external_event()`.

    A class keyword would serve only the consumer's copy, and gives one type
    string per class. Every reader of the registry would also need an exemption
    for the copy.

10. **A wrong class keyword raises at class creation, with a message that names
    the fix.**

    - A Pydantic setting such as `frozen=True` or `extra="allow"` raises, and
      the message names the Protean form where one exists.
    - An unknown or misspelled keyword raises, with "did you mean" when a close
      name exists. The keywords are the public option names.
    - An inner class named `Meta` raises, and the message names the class
      keywords.

    Pydantic reads its own settings from class keywords with no error, and
    `extra="allow"` would make an element accept unknown constructor arguments.
    Pydantic stays out of Protean's public surface.

11. **Each base declares a typed `__init_subclass__`, and the mypy plugin checks
    class keywords on the Pydantic kinds.**

    - The ten plain-class kinds are the three handler kinds, projectors, the
      two service kinds, repositories, database models, subscribers and
      upcasters. On
      these, pyright and mypy with no plugin report a wrong keyword name and a
      wrong keyword type.
    - The eight kinds built on Pydantic are aggregates, entities, value
      objects, commands, events, queries, projections and process managers. On
      these, neither checker reports a wrong keyword.
      The mypy plugin type-checks the keywords against the base's
      `__init_subclass__`.
    - The plugin keeps its typing of the added `id`.

    A required mypy plugin is an acceptable cost for a check that reports the
    error before the code runs.

12. **The method decorators stay.** `@handle`, `@on`, `@apply`, `@invariant`,
    `@use_case` and `@read` mark methods and register nothing in a domain. All
    six are imported from `protean`, beside the bases. `on`, the projector's
    alias for `handle`, joins the other five there.

13. **The framework registers its own classes through a private method.** Fact
    events, transition events and the per-provider outbox and inbox classes
    register that way. A class the framework builds on an element base for its
    own use, such as an adapter's model or a default repository, carries a
    private mark and registers in no domain. A marked class is exempt from the
    end-of-`init()` check and from the "not registered in a domain" error. The
    mark is the class's own and is not inherited, so a subclass of an adapter's
    model registers as usual.

    The framework registers its own classes with options that authors may not
    use, such as `internal=True`, and the outbox options differ per database.
    Public `register(cls)` takes no options. An adapter's subclass of an element
    base is no element of the domain, and without the mark it would register as
    a second copy and raise.

14. **The element decorators and the options of `register()` are removed in the
    release that ships the class form, with no deprecation period and no stub.**

    - `protean upgrade <path>` rewrites each old form to the class form, and
      `protean upgrade --check <path>` lists each old form by file and line with
      its fix. The command reads the source and imports nothing, because an old
      decorator fails on import.
    - `register_database_model()` is removed. A database model is a class
      statement like every other element.
    - The same command rewrites the field forms that ADR-0050 removes.
    - `protean upgrade --check` replaces `protean upgrade-check`. It runs the
      old-form checks first, and when `--domain` is given, the readiness checks
      and options of `upgrade-check`. Code with an old decorator loads only
      after the rewrite, so the old-form checks come first.

    This departs from the warn-first rule of ADR-0004. Before this decision, no
    code base ran Protean in production. An old form that still runs keeps
    teaching an AI to write it. The skills, the agent context and the MCP server teach the class
    form before an AI writes code, and both type checkers report a removed name
    in their default mode.

15. **This ADR supersedes ADR-0047.** With no decorator, the mypy plugin needs
    no hook that makes a decorated class a subclass of its base. ADR-0050 lists
    `field` in `dataclass_transform` on the bases, so both checkers type the
    constructor and the plugin builds none. A mixin listed as a base stays in
    the class.

16. **Domains share only value objects and events.** Every other element lives
    in one domain's folder. It names only that domain's elements, shared value
    objects and events from other domains.

    - A domain uses another domain's event through `register_external_event()`
      (decision 9).
    - A value object outside every domain's folder with no `part_of` serves
      every domain whose elements name its class in a field (decision 7).
    - An abstract base outside every domain's folder with no `domain=` serves
      every domain that subclasses it, as a mixin does. No domain holds an
      abstract class, so it carries no domain's values.
    - A class in a domain's folder whose `domain=`, `part_of` class or concrete
      parent class is in another domain raises (decision 3).
    - A concrete class of any other kind outside every domain's folder raises at
      the end of `init()` when the domain's traversal is the first to import it
      (decision 4).
    - Outside every domain's folder, `domain=` and `register(cls)` serve test
      domains and domains started with `init(traverse=False)`.

    Protean assumes that each domain could later run in its own process, so
    each domain's elements stay inside that domain.

## Consequences

**Positive:**

- An element has one form, and the class in the registry is the class the
  author wrote.
- A mixin listed as a base stays in the class.
- Options act at class creation, so an abstract base gets no `id`.
- Both type checkers report a wrong option on the plain-class kinds. mypy with
  Protean's plugin reports one on every kind.
- An element module no longer imports the domain object.
- A class shared by two live domains raises, where it sent messages to the
  wrong domain.

**Negative:**

- On the Pydantic kinds only the mypy plugin and the run time report a wrong
  class keyword. pyright reports none there.
- The plugin's keyword check builds mypy syntax nodes and relies on a guard in
  mypy's `__init_subclass__` check. Both are outside mypy's documented plugin
  API, so a mypy release can break the check. Keywords passed as `**opts` in a class header
  go unchecked.
- Inside a domain's folder the class statement does not show its domain. A
  reader learns it from the folder.
- `init()` imports every module at any depth of the domain's folder. Before
  this decision it went one subfolder deep. A script or test module inside the
  folder runs its module-level code at `init()`.
- Two running domains cannot share one class, apart from a value object outside
  every domain's folder with no `part_of`.
- A consumer's copy of an external event looks like any event in its class
  statement. Only the `register_external_event()` call shows that it is
  external.
- Every class the framework builds on an element base needs the private mark.
  A new place that builds one and misses the mark raises the one-live-domain
  error.
- Every decorated class in Protean's docs, tests, skills and example
  applications is rewritten. A test class registered with several option sets
  becomes one class per set.
- The stable surface convention on bases is reversed, and the change departs
  from ADR-0004's warn-first rule.
- `protean upgrade-check` is removed. A script that calls it changes to
  `protean upgrade --check`.
- No stub keeps a removed decorator. An AI author with no Protean skills or
  agent context gets Python's own error, such as
  `'Domain' object has no attribute 'aggregate'`, which names no fix.
- A class outside every domain's folder that no traversal loads is checked by
  no domain at `init()`. The error comes when code builds the class or asks
  for its repository. A handler of that kind that nobody registers never runs
  and raises nothing. Under decision 16 only a test or a domain started with
  `init(traverse=False)` declares one.

## Alternatives Considered

- **Keep the decorator and have the class subclass its base**
  (`@shop.aggregate class Order(Aggregate):`). Rejected: each class then names
  its kind twice, and a type checker still needs ADR-0047's hook to tie the
  options to the class.
- **Read the base from the domain object** (`class Order(shop.Aggregate):`).
  Rejected: mypy refuses an attribute of a variable as a base class.
- **Put the options in a `Meta` inner class.** Rejected: no type checker reports
  a wrong name or type in an inner class, and a typed `__init_subclass__`
  checks class keywords. ADR-0014 rejected a `Meta` class for the same options
  and kept them in one place. Pydantic v2 deprecates its inner `Config` class
  for class keywords and `ConfigDict`.
- **Write `domain=` on every concrete class, and give no domain through
  `part_of`.** Rejected: a command, an event or an entity names its aggregate by
  a string, because the aggregate's module imports its events. Every element
  module would then import the domain object.
- **Let `domain=` override the folder, as Django's `app_label` does.**
  Rejected: a class would have two sources for its domain. Django documents
  `app_label` only for a model outside every installed application.
- **Raise at the end of `init()` for a class with no domain whose string
  `part_of` names one of the domain's aggregates.** Rejected: under decision
  16 the check reaches only test classes. A test process imports every test
  module before the first test, so one test domain's `init()` would raise for
  another module's class that waits for `register(cls)`.
- **Raise for every module file loaded twice.** Rejected: after
  `domain.close()` and a reload of every module, the folder holds one complete
  set of classes, and a notebook user would restart the process after each edit.
- **Leave out every class that a closed domain held.** Rejected: a new domain
  that claims the folder of a closed one finds its modules already imported, so
  it would register no class and raise nothing.
- **Remove `register()` from the public surface.** Rejected: a test domain and
  a domain started with `init(traverse=False)` need a way to register a class
  with no domain.
- **Raise at class creation for a concrete class with no domain.** Rejected: a
  class with a string `part_of` gets its domain only at `init()`, because the
  aggregate's module imports its events.
- **Give each domain its own subclass of a shared value object**
  (`class Money(SharedMoney): pass`). Rejected: a value object has no stream
  and no handler map, so one class serves every domain with no fault.
- **Map an external event with a class keyword (`external_type=`).** Rejected:
  it serves one of the two uses of `register_external_event()` and adds an
  exemption to every reader of the registry.
- **Keep a stub for each removed decorator that raises with the new form.**
  Rejected: the skills, the agent context and the MCP server teach the new
  form, a type checker reports a removed name in its default mode and stays
  silent on a stub, and each stub is code to keep.
- **Give each test module one module-level domain.** Rejected: the tests of a
  module would share one registry, and every test class would name the
  module's domain with `domain=`, which an application's class statement inside
  its folder never writes. A per-test fixture also gives each test control over
  its own domain.

## Dependencies

- The field form of ADR-0050, which removes `protean.fields.ValueObject`, so
  that `ValueObject` names only the base.
- A process manager that gets no added `id` in either form, so that the class
  statement and the decorator declare the same fields.
- A domain that keeps its own list of the classes it holds, so that `close()`
  releases them after a test fixture has emptied the registry.
