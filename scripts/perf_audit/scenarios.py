"""The operations the audit measures.

Each scenario runs one operation at several sizes along one axis, and states
how the cost of the operation should grow with that size. A ``flat`` scenario
says the size has nothing to do with the work: loading one aggregate should
cost the same with ten rows in the table as with ten thousand.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from itertools import count, cycle
from types import ModuleType, SimpleNamespace
from typing import Any

import protean
import protean.fields
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Entity,
    Event,
    EventHandler,
    Index,
    ProcessManager,
    Projection,
    Projector,
    Q,
    UnitOfWork,
    ValueObject,
    current_domain,
    handle,
    invariant,
    on,
)
from protean.core.aggregate import apply, atomic_change
from protean.fields import Float, HasMany, Identifier, Integer, String
from protean.fields import ValueObject as ValueObjectField
from protean.server import Engine

SIZES = (8, 16, 32, 64)
# Above the default query limit of 100 rows.
COMPLETE_AT = 150
MEMORY = ("memory",)
DATABASES = ("memory", "sqlite", "postgresql")


@dataclass
class Operation:
    """One measured call. ``prepare`` builds its input outside the measurement."""

    run: Callable[[Any], Any]
    prepare: Callable[[], Any] = lambda: None
    # Returns how many of the ``n`` items the result covers.
    handled: Callable[[Any], int] | None = None


@dataclass
class Scenario:
    name: str
    axis: str
    expect: str
    build: Callable[[str, int], tuple[Domain, Operation]]
    backends: tuple[str, ...]
    sizes: tuple[int, ...] = SIZES
    # Statements and commits a hand-written version would send at size ``n``.
    needs: Callable[[int], int] | None = None
    # Reads leave nothing behind, so the audit can look for leaked objects.
    pure: bool = False
    # Runs once in a process, so work it repeats in the next run costs nothing.
    startup: bool = False
    # The engine takes several reads to drain, so its counts vary a little.
    engine: bool = False
    redis: bool = False


SCENARIOS: list[Scenario] = []


def scenario(
    name: str,
    *,
    axis: str,
    expect: str,
    backends: tuple[str, ...] = MEMORY,
    **options: Any,
) -> Callable:
    """Register the decorated builder as a scenario."""

    def register(build: Callable[[str, int], tuple[Domain, Operation]]) -> Callable:
        SCENARIOS.append(Scenario(name, axis, expect, build, backends, **options))
        return build

    return register


URLS = {
    "sqlite": "sqlite:///{workdir}/audit.db",
    "postgresql": "postgresql://postgres:postgres@localhost:55432/postgres",
    "redis": "redis://localhost:56379/0",
    "workdir": ".perf-audit",
    "domain": "PerfAudit",
}


# A new name for each domain keeps its Redis streams apart from earlier ones.
_NUMBER = count()


def make_domain(backend: str, *, stream: bool = False, **config: Any) -> Domain:
    """Return an unregistered domain whose store and event store use *backend*."""
    domain = Domain(URLS["workdir"], name=f"{URLS['domain']}N{next(_NUMBER)}")
    domain.config["command_processing"] = "sync"
    domain.config["event_processing"] = "sync"
    if backend == "memory":
        database = {"provider": "memory"}
        store = {"provider": "memory"}
    else:
        url = URLS[backend].format(workdir=URLS["workdir"])
        database = {"provider": backend, "database_uri": url}
        # SQLite locks a whole file for one writer, so the event store has its own.
        store = {
            "provider": "sql",
            "database_uri": url.replace("audit.db", "events.db"),
        }
    domain.config["databases"]["default"] = database
    domain.config["event_store"] = store
    if stream:
        domain.config["server"]["default_subscription_type"] = "stream"
    for key, value in config.items():
        domain.config[key] = value
    return domain


def ready(domain: Domain, *elements: type) -> None:
    """Register *elements*, initialise *domain* and create its tables."""
    for element in elements:
        domain.register(element)
    domain.init(traverse=False)
    with domain.domain_context():
        domain.drop_database()
        domain.setup_database()


# --- the model ---------------------------------------------------------------


def shop() -> SimpleNamespace:
    """Return fresh classes for a small order model."""

    class Address(ValueObject):
        street: String(max_length=50)
        city: String(max_length=50)

    class Order(Aggregate, indexes=[Index("status")]):
        name: String(max_length=50, required=True)
        total: Float()
        status: String(max_length=20)
        address = ValueObjectField(Address)
        items = HasMany("Item")

        @invariant.post
        def total_is_not_negative(self) -> None:
            assert self.total is None or self.total >= 0

    class Item(Entity, part_of=Order):
        sku: String(max_length=50, required=True)
        quantity: Integer(min_value=1)
        price: Float()

    class Placed(Event, part_of=Order):
        order_id: Identifier(required=True)
        name: String()

    class Place(Command, part_of=Order):
        name: String(required=True)

    class PlaceHandler(CommandHandler, part_of=Order):
        @handle(Place)
        def place(self, command: Place) -> None:
            order = Order(name=command.name, total=1.0)
            order.raise_(Placed(order_id=order.id, name=order.name))
            current_domain.repository_for(Order).add(order)

    serial = count()

    def make(children: int = 0) -> Any:
        number = next(serial)
        return Order(
            name=f"order {number}",
            total=number + 0.5,
            address=Address(street=f"Main {number}", city=f"City {number}"),
            items=[
                Item(sku=f"s{i}", quantity=i + 1, price=i + 0.5)
                for i in range(children)
            ],
        )

    return SimpleNamespace(
        Address=Address,
        Order=Order,
        Item=Item,
        Placed=Placed,
        Place=Place,
        PlaceHandler=PlaceHandler,
        make=make,
        elements=(Address, Order, Item, Placed, Place, PlaceHandler),
    )


def shop_domain(
    backend: str, *extra: type, model: Any = None, **config: Any
) -> tuple[Domain, Any]:
    model = model or shop()
    domain = make_domain(backend, **config)
    ready(domain, *model.elements, *extra)
    return domain, model


def from_source(source: str) -> dict[str, Any]:
    """Return the names *source* defines, for classes whose size varies."""
    # Protean resolves an annotation through the module of the class.
    module = ModuleType("perf_audit_model")
    vars(module).update(vars(protean.fields) | vars(protean) | {"apply": apply})
    module.__name__ = "perf_audit_model"
    sys.modules[module.__name__] = module
    exec(source, vars(module))  # noqa: S102 - the source is built in this file
    return vars(module)


# --- objects -----------------------------------------------------------------


@scenario("Create an aggregate", axis="fields", expect="linear", pure=True)
def create_by_fields(backend: str, n: int) -> tuple[Domain, Operation]:
    lines = "\n".join(f"    f{i}: String()" for i in range(n))
    Wide = from_source(f"class Wide(Aggregate):\n{lines}\n")["Wide"]
    domain = make_domain(backend)
    ready(domain, Wide)
    values = {f"f{i}": "x" for i in range(n)}
    return domain, Operation(lambda _: Wide(**values))


@scenario("Create an aggregate", axis="methods on its class", expect="flat", pure=True)
def create_by_methods(backend: str, n: int) -> tuple[Domain, Operation]:
    lines = "\n".join(f"    def m{i}(self): pass" for i in range(n))
    Busy = from_source(f"class Busy(Aggregate):\n    name: String()\n{lines}\n")["Busy"]
    domain = make_domain(backend)
    ready(domain, Busy)
    return domain, Operation(lambda _: Busy(name="x"))


@scenario(
    "Create an aggregate",
    axis="children",
    expect="linear",
    backends=DATABASES,
    pure=True,
    needs=lambda n: 0,
)
def create_by_children(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    return domain, Operation(lambda _: model.make(n))


@scenario("Create an aggregate", axis="elements in the domain", expect="flat")
def create_by_domain_size(backend: str, n: int) -> tuple[Domain, Operation]:
    extra = from_source(
        "\n".join(f"class E{i}(Aggregate):\n    a: String()" for i in range(n))
    )
    domain, model = shop_domain(backend, *(extra[f"E{i}"] for i in range(n)))
    return domain, Operation(lambda _: model.make(1))


@scenario("Set one attribute", axis="children", expect="flat", pure=True)
def set_by_children(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    with domain.domain_context():
        order = model.make(n)
    return domain, Operation(lambda _: setattr(order, "status", "open"))


@scenario("Set one attribute", axis="fields", expect="flat", pure=True)
def set_by_fields(backend: str, n: int) -> tuple[Domain, Operation]:
    lines = "\n".join(f"    f{i}: String()" for i in range(n))
    Wide = from_source(f"class Wide(Aggregate):\n{lines}\n")["Wide"]
    domain = make_domain(backend)
    ready(domain, Wide)
    with domain.domain_context():
        wide = Wide(**{f"f{i}": "x" for i in range(n)})
    return domain, Operation(lambda _: setattr(wide, "f0", "y"))


@scenario("Add one child", axis="children already there", expect="flat")
def append_child(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    return domain, Operation(
        lambda order: order.add_items(model.Item(sku="new", quantity=1, price=1.0)),
        lambda: model.make(n),
    )


@scenario("Change one child", axis="children", expect="flat")
def change_child(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    return domain, Operation(
        lambda item: setattr(item, "quantity", 5), lambda: model.make(n).items[0]
    )


@scenario("Convert to a dict", axis="children", expect="linear", pure=True)
def to_dict(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    return domain, Operation(lambda order: order.to_dict(), lambda: model.make(n))


@scenario("Raise events", axis="events", expect="linear")
def raise_events(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)

    def run(order: Any) -> None:
        for i in range(n):
            order.raise_(model.Placed(order_id=order.id, name=f"event {i}"))

    return domain, Operation(run, model.make)


@scenario("Add children one at a time", axis="children", expect="linear")
def add_children(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)

    def run(order: Any) -> int:
        for i in range(n):
            order.add_items(model.Item(sku=f"s{i}", quantity=i + 1, price=1.0))
        return len(order.items)

    return domain, Operation(run, model.make, handled=int)


@scenario("Add children in one atomic change", axis="children", expect="linear")
def add_children_together(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)

    def run(order: Any) -> int:
        with atomic_change(order):
            for i in range(n):
                order.add_items(model.Item(sku=f"s{i}", quantity=i + 1, price=1.0))
        return len(order.items)

    return domain, Operation(run, model.make, handled=int)


@scenario("Extend a list field", axis="values added", expect="linear")
def extend_list(backend: str, n: int) -> tuple[Domain, Operation]:
    Tagged = from_source(
        "class Tagged(Aggregate):\n    tags: List(content_type=str)\n"
    )["Tagged"]
    domain = make_domain(backend)
    ready(domain, Tagged)

    def run(tagged: Any) -> int:
        for i in range(n):
            tagged.tags += [f"tag {i}"]
        return len(tagged.tags)

    return domain, Operation(run, lambda: Tagged(tags=[]), handled=int)


@scenario("Append to a list field", axis="values already there", expect="flat")
def append_to_list(backend: str, n: int) -> tuple[Domain, Operation]:
    Tagged = from_source(
        "class Tagged(Aggregate):\n    tags: List(content_type=str)\n"
    )["Tagged"]
    domain = make_domain(backend)
    ready(domain, Tagged)
    return domain, Operation(
        lambda tagged: tagged.tags.append("new"),
        lambda: Tagged(tags=[f"tag {i}" for i in range(n)]),
    )


@scenario(
    "Start a domain", axis="elements in the domain", expect="linear", startup=True
)
def start_domain(backend: str, n: int) -> tuple[Domain, Operation]:
    source = "\n".join(
        f"class A{i}(Aggregate):\n    a: String()\n"
        f"class V{i}(Event, part_of=A{i}):\n    a: String()\n"
        for i in range(n)
    )

    def prepare() -> Domain:
        names = from_source(source)
        domain = make_domain(backend)
        for i in range(n):
            domain.register(names[f"A{i}"])
            domain.register(names[f"V{i}"])
        return domain

    return shop_domain(backend)[0], Operation(
        lambda new: new.init(traverse=False), prepare
    )


@scenario("Append to a child list", axis="children already there", expect="flat")
def append_child_directly(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    return domain, Operation(
        lambda order: order.items.append(model.Item(sku="new", quantity=1, price=1.0)),
        lambda: model.make(n),
    )


@scenario("Set several attributes", axis="attributes", expect="linear")
def set_several(backend: str, n: int) -> tuple[Domain, Operation]:
    lines = "\n".join(f"    f{i}: String()" for i in range(n))
    Wide = from_source(f"class Wide(Aggregate):\n{lines}\n")["Wide"]
    domain = make_domain(backend)
    ready(domain, Wide)

    def run(wide: Any) -> None:
        for i in range(n):
            setattr(wide, f"f{i}", "y")

    return domain, Operation(run, lambda: Wide(**{f"f{i}": "x" for i in range(n)}))


@scenario("Create an aggregate", axis="keys in a dict field", expect="linear")
def create_by_dict_keys(backend: str, n: int) -> tuple[Domain, Operation]:
    Loose = from_source("class Loose(Aggregate):\n    data: Dict()\n")["Loose"]
    domain = make_domain(backend)
    ready(domain, Loose)
    return domain, Operation(
        lambda data: Loose(data=data), lambda: {f"k{i}": i for i in range(n)}
    )


# --- persistence -------------------------------------------------------------


@scenario(
    "Save a new aggregate",
    axis="children",
    expect="linear",
    backends=DATABASES,
    needs=lambda n: 3,
)
def save_new(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    return domain, Operation(
        lambda order: domain.repository_for(model.Order).add(order),
        lambda: model.make(n),
    )


@scenario(
    "Save one changed attribute",
    axis="children",
    expect="flat",
    backends=DATABASES,
    needs=lambda n: 2,
)
def save_changed_root(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    repo = domain.repository_for(model.Order)
    with domain.domain_context():
        order = model.make(n)
        repo.add(order)

    def prepare() -> Any:
        loaded = repo.get(order.id)
        len(loaded.items)
        loaded.name = "changed"
        return loaded

    return domain, Operation(repo.add, prepare)


@scenario(
    "Save one changed child",
    axis="children",
    expect="flat",
    backends=DATABASES,
    needs=lambda n: 3,
)
def save_changed_child(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    repo = domain.repository_for(model.Order)
    with domain.domain_context():
        order = model.make(n)
        repo.add(order)
    ticks = iter(range(1, 10_000))

    def prepare() -> Any:
        loaded = repo.get(order.id)
        loaded.items[0].quantity = next(ticks)
        return loaded

    return domain, Operation(repo.add, prepare)


@scenario(
    "Remove one child",
    axis="children",
    expect="flat",
    backends=DATABASES,
    needs=lambda n: 4,
)
def remove_child(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    repo = domain.repository_for(model.Order)

    def prepare() -> Any:
        order = model.make(n)
        repo.add(order)
        loaded = repo.get(order.id)
        loaded.remove_items(loaded.items[0])
        return loaded

    return domain, Operation(repo.add, prepare)


@scenario(
    "Find one of many matches",
    axis="rows that match",
    expect="flat",
    backends=DATABASES,
    needs=lambda n: 2,
)
def first_match(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    repo = domain.repository_for(model.Order)
    _add_open_orders(domain, model, n)
    return domain, Operation(lambda _: repo.query.filter(status="open").first)


@scenario(
    "Ask whether any row matches",
    axis="rows that match",
    expect="flat",
    backends=DATABASES,
    needs=lambda n: 1,
)
def any_match(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    repo = domain.repository_for(model.Order)
    _add_open_orders(domain, model, n)
    return domain, Operation(lambda _: bool(repo.query.filter(status="open")))


@scenario(
    "Update every match",
    axis="rows that match",
    expect="linear",
    backends=DATABASES,
    needs=lambda n: 2,
)
def update_matches(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    repo = domain.repository_for(model.Order)
    _add_open_orders(domain, model, n)
    return domain, Operation(
        lambda _: repo.query.filter(status="open").update(total=5.0), handled=int
    )


@scenario(
    "Ask whether a repository holds a match",
    axis="rows that match",
    expect="flat",
    backends=DATABASES,
    needs=lambda n: 1,
)
def exists(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    repo = domain.repository_for(model.Order)
    _add_open_orders(domain, model, n)
    return domain, Operation(lambda _: repo.exists(Q(status="open")))


@scenario(
    "Load one aggregate twice in a unit of work",
    axis="children",
    expect="linear",
    backends=DATABASES,
    needs=lambda n: 3,
)
def load_twice(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    repo = domain.repository_for(model.Order)
    with domain.domain_context():
        order = model.make(n)
        repo.add(order)

    def run(_: Any) -> None:
        with UnitOfWork():
            repo.get(order.id)
            repo.get(order.id)

    return domain, Operation(run)


def _add_open_orders(domain: Domain, model: Any, n: int) -> None:
    repo = domain.repository_for(model.Order)
    with domain.domain_context():
        for _ in range(n):
            order = model.make()
            order.status = "open"
            repo.add(order)


@scenario(
    "Load an aggregate and its children",
    axis="children",
    expect="linear",
    backends=DATABASES,
    pure=True,
    needs=lambda n: 3,
)
def load(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    repo = domain.repository_for(model.Order)
    with domain.domain_context():
        orders = [model.make(n) for _ in range(2)]
        for order in orders:
            repo.add(order)
    ids = cycle([order.id for order in orders])
    return domain, Operation(
        lambda order_id: len(repo.get(order_id).items), lambda: next(ids), handled=int
    )


@scenario(
    "Load one aggregate",
    axis="rows stored",
    expect="flat",
    backends=DATABASES,
    pure=True,
    needs=lambda n: 2,
)
def load_by_rows(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    repo = domain.repository_for(model.Order)
    with domain.domain_context():
        orders = [model.make() for _ in range(n)]
        for order in orders:
            repo.add(order)
    ids = cycle([order.id for order in orders])
    return domain, Operation(repo.get, lambda: next(ids))


@scenario(
    "Read a page of 5 rows",
    axis="rows stored",
    expect="flat",
    backends=DATABASES,
    pure=True,
    needs=lambda n: 2,
)
def page(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    repo = domain.repository_for(model.Order)
    with domain.domain_context():
        for _ in range(n):
            repo.add(model.make())
    return domain, Operation(lambda _: repo.query.limit(5).all().items)


@scenario(
    "Read a list with children",
    axis="aggregates in the list",
    expect="linear",
    backends=DATABASES,
    pure=True,
    needs=lambda n: 3,
)
def list_with_children(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    repo = domain.repository_for(model.Order)
    with domain.domain_context():
        for _ in range(n):
            repo.add(model.make(2))
    return domain, Operation(
        lambda _: [len(order.items) for order in repo.query.limit(n).all().items],
        handled=len,
    )


@scenario(
    "Save aggregates in one unit of work",
    axis="aggregates",
    expect="linear",
    backends=DATABASES,
    needs=lambda n: 2,
)
def save_many(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    repo = domain.repository_for(model.Order)

    def run(orders: list[Any]) -> None:
        with UnitOfWork():
            for order in orders:
                repo.add(order)

    return domain, Operation(run, lambda: [model.make() for _ in range(n)])


# --- commands and events -----------------------------------------------------


@scenario(
    "Process a command",
    axis="commands processed before",
    expect="flat",
    backends=DATABASES,
    needs=lambda n: 6,
)
def process_command(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    with domain.domain_context():
        for _ in range(n):
            domain.process(model.Place(name="earlier"))
    return domain, Operation(domain.process, lambda: model.Place(name="now"))


@scenario("Process a command", axis="unrelated handlers", expect="flat")
def process_by_handlers(backend: str, n: int) -> tuple[Domain, Operation]:
    source = "\n".join(
        f"class A{i}(Aggregate):\n    a: String()\n"
        f"class C{i}(Command, part_of=A{i}):\n    a: String()\n"
        f"class V{i}(Event, part_of=A{i}):\n    a: String()\n"
        f"class H{i}(CommandHandler, part_of=A{i}):\n"
        f"    @handle(C{i})\n    def run(self, command): pass\n"
        f"class L{i}(EventHandler, part_of=A{i}):\n"
        f"    @handle(V{i})\n    def run(self, event): pass\n"
        for i in range(n)
    )
    extra = from_source(source)
    names = [f"{kind}{i}" for kind in "ACVHL" for i in range(n)]
    domain, model = shop_domain(backend, *(extra[name] for name in names))
    return domain, Operation(domain.process, lambda: model.Place(name="now"))


@scenario(
    "Commit events",
    axis="events in the unit of work",
    expect="linear",
    backends=DATABASES,
    needs=lambda n: 5,
)
def commit_events(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)

    def prepare() -> Any:
        order = model.make()
        for i in range(n):
            order.raise_(model.Placed(order_id=order.id, name=f"event {i}"))
        return order

    return domain, Operation(domain.repository_for(model.Order).add, prepare)


@scenario(
    "Commit events to the outbox",
    axis="events in the unit of work",
    expect="linear",
    backends=DATABASES,
    needs=lambda n: 6,
)
def commit_outbox(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(
        backend,
        enable_outbox=True,
        event_processing="async",
        stream=True,
    )

    def prepare() -> Any:
        order = model.make()
        for i in range(n):
            order.raise_(model.Placed(order_id=order.id, name=f"event {i}"))
        return order

    return domain, Operation(domain.repository_for(model.Order).add, prepare)


@scenario(
    "Project one event",
    axis="rows in the projection",
    expect="flat",
    backends=DATABASES,
    needs=lambda n: 8,
)
def project(backend: str, n: int) -> tuple[Domain, Operation]:
    model = shop()

    class Summary(Projection):
        order_id: Identifier(identifier=True)
        name: String()

    class SummaryProjector(Projector, projector_for=Summary, aggregates=[model.Order]):
        @on(model.Placed)
        def placed(self, event: Any) -> None:
            repo = current_domain.repository_for(Summary)
            repo.add(Summary(order_id=event.order_id, name=event.name))

    domain, _ = shop_domain(backend, Summary, SummaryProjector, model=model)
    with domain.domain_context():
        for _ in range(n):
            domain.process(model.Place(name="earlier"))
    return domain, Operation(domain.process, lambda: model.Place(name="now"))


@scenario(
    "Process a command",
    axis="handlers of its event",
    expect="linear",
    backends=DATABASES,
)
def command_by_event_handlers(backend: str, n: int) -> tuple[Domain, Operation]:
    model = shop()
    listeners = [_listener(model, f"Listener{i}", []) for i in range(n)]
    domain = make_domain(backend)
    for listener in listeners:
        domain.register(listener, part_of=model.Order)
    ready(domain, *model.elements)
    names = count()
    return domain, Operation(
        domain.process, lambda: model.Place(name=f"order {next(names)}")
    )


@scenario(
    "Handle one event in a process manager",
    axis="events it handled before",
    expect="flat",
    backends=DATABASES,
)
def process_manager(backend: str, n: int) -> tuple[Domain, Operation]:
    model = shop()

    class Fulfilment(ProcessManager):
        order_id: Identifier()
        steps: Integer(default=0)

        @handle(model.Placed, start=True, correlate="order_id")
        def placed(self, event: Any) -> None:
            self.steps += 1

    domain = make_domain(backend)
    for element in model.elements:
        domain.register(element)
    domain.register(Fulfilment, stream_categories=[f"{domain.normalized_name}::order"])
    ready(domain)
    with domain.domain_context():
        order = model.make()

    def prepare() -> Any:
        order.raise_(model.Placed(order_id=order.id, name="x"))
        return order._events[-1]

    with domain.domain_context():
        for _ in range(n):
            Fulfilment._handle(prepare())
    return domain, Operation(Fulfilment._handle, prepare)


# --- event sourcing ----------------------------------------------------------


LEDGER = """
class Opened(Event, part_of="Account"):
    id: Identifier(required=True)

class Deposited(Event, part_of="Account"):
    id: Identifier(required=True)
    amount: Integer()

class Account(Aggregate, event_sourced=True):
    id: Identifier(identifier=True)
    balance: Integer()

    @apply
    def opened(self, event: Opened) -> None:
        self.id = event.id
        self.balance = 0

    @apply
    def deposited(self, event: Deposited) -> None:
        self.balance += event.amount
"""


def ledger(backend: str, **config: Any) -> tuple[Domain, Any]:
    model = SimpleNamespace(**from_source(LEDGER))
    domain = make_domain(backend, **config)
    ready(domain, model.Account, model.Opened, model.Deposited)
    return domain, model


def open_account(model: Any, events: int) -> Any:
    account = model.Account(id="a-1", balance=0)
    account.raise_(model.Opened(id="a-1"))
    for _ in range(events - 1):
        account.raise_(model.Deposited(id="a-1", amount=1))
    return account


@scenario(
    "Load an event-sourced aggregate",
    axis="events in its stream",
    expect="linear",
    backends=DATABASES,
    pure=True,
    needs=lambda n: 2,
)
def load_stream(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = ledger(backend, snapshot_threshold=100_000)
    repo = domain.repository_for(model.Account)
    with domain.domain_context():
        repo.add(open_account(model, n))
    # The first event opens the account, and each later one adds 1 to the balance.
    return domain, Operation(
        lambda _: repo.get("a-1"), handled=lambda account: int(account.balance) + 1
    )


@scenario(
    "Load an event-sourced aggregate",
    axis="events in other streams",
    expect="flat",
    backends=DATABASES,
    pure=True,
    needs=lambda n: 2,
)
def load_among_streams(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = ledger(backend, snapshot_threshold=100_000)
    repo = domain.repository_for(model.Account)
    with domain.domain_context():
        repo.add(open_account(model, 3))
        for i in range(n):
            other = model.Account(id=f"b-{i}", balance=0)
            other.raise_(model.Opened(id=f"b-{i}"))
            repo.add(other)
    return domain, Operation(lambda _: repo.get("a-1"))


@scenario(
    "Save one event",
    axis="events in its stream",
    expect="flat",
    backends=DATABASES,
    needs=lambda n: 3,
)
def append_event(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = ledger(backend, snapshot_threshold=100_000)
    repo = domain.repository_for(model.Account)
    with domain.domain_context():
        repo.add(open_account(model, n))

    def prepare() -> Any:
        account = repo.get("a-1")
        account.raise_(model.Deposited(id="a-1", amount=1))
        return account

    return domain, Operation(repo.add, prepare)


# --- the engine --------------------------------------------------------------


class PatientEngine(Engine):
    """An engine whose test mode runs until it is idle, for up to a minute a cycle."""

    async def _wait_for_test_mode_idle(self, timeout: float) -> bool:
        # The usual cycles end after about a second. On a slow machine that is in
        # the middle of a batch, whose outbox rows then stay locked for minutes.
        return await super()._wait_for_test_mode_idle(max(timeout, 60))


def drain(domain: Domain, seen: list[str], expected: int) -> None:
    """Run the engine until *seen* holds every message.

    Raises:
        RuntimeError: Five runs in a row handled no further message.
    """
    idle, handled = 0, 0
    while handled < expected:
        PatientEngine(domain, test_mode=True).run()
        idle = 0 if len(set(seen)) > handled else idle + 1
        handled = len(set(seen))
        if idle == 5:
            raise RuntimeError(f"handled {handled} of {expected} messages")


def _listener(model: Any, name: str, seen: list[str]) -> type:
    """Return an event handler class that adds its name and each order id to *seen*."""

    def placed(self: Any, event: Any) -> None:
        seen.append(f"{name} {event.order_id}")

    return type(name, (EventHandler,), {"placed": handle(model.Placed)(placed)})


def listening(backend: str, seen: list[str], *, stream: bool) -> tuple[Domain, Any]:
    """Return a domain whose one event handler adds each order id to *seen*."""
    model = shop()

    class Listener(EventHandler, part_of=model.Order):
        @handle(model.Placed)
        def placed(self, event: Any) -> None:
            seen.append(event.order_id)

    config: dict[str, Any] = {"event_processing": "async"}
    if stream:
        config |= {
            "enable_outbox": True,
            "brokers": {"default": {"provider": "redis", "URI": URLS["redis"]}},
        }
    domain, _ = shop_domain(backend, Listener, model=model, stream=stream, **config)
    return domain, model


def _draining(backend: str, n: int, *, stream: bool) -> tuple[Domain, Operation]:
    seen: list[str] = []
    domain, model = listening(backend, seen, stream=stream)

    def prepare() -> None:
        for i in range(n):
            domain.process(model.Place(name=f"order {i}"))
        seen.clear()

    return domain, Operation(
        lambda _: drain(domain, seen, n), prepare, handled=lambda _: len(set(seen))
    )


@scenario(
    "Drain the event store with the engine",
    axis="messages waiting",
    expect="linear",
    backends=DATABASES,
    engine=True,
)
def engine_event_store(backend: str, n: int) -> tuple[Domain, Operation]:
    return _draining(backend, n, stream=False)


@scenario(
    "Drain the outbox and Redis with the engine",
    axis="messages waiting",
    expect="linear",
    backends=("sqlite", "postgresql"),
    engine=True,
    redis=True,
)
def engine_stream(backend: str, n: int) -> tuple[Domain, Operation]:
    return _draining(backend, n, stream=True)


@scenario(
    "Drain the event store with the engine",
    axis="handlers of one event",
    expect="linear",
    sizes=(2, 4, 8, 16),
    engine=True,
)
def engine_by_handlers(backend: str, n: int) -> tuple[Domain, Operation]:
    model = shop()
    seen: list[str] = []
    listeners = [_listener(model, f"Listener{i}", seen) for i in range(n)]
    domain = make_domain(backend, event_processing="async")
    for listener in listeners:
        domain.register(listener, part_of=model.Order)
    ready(domain, *model.elements)

    def prepare() -> None:
        for i in range(5):
            domain.process(model.Place(name=f"order {i}"))
        seen.clear()

    return domain, Operation(lambda _: drain(domain, seen, 5 * n), prepare)


@scenario(
    "Drain the event store with a handler that saves",
    axis="messages waiting",
    expect="linear",
    backends=("postgresql",),
    engine=True,
)
def engine_saving(backend: str, n: int) -> tuple[Domain, Operation]:
    model = shop()
    seen: list[str] = []

    class Closer(EventHandler, part_of=model.Order):
        @handle(model.Placed)
        def placed(self, event: Any) -> None:
            repo = current_domain.repository_for(model.Order)
            order = repo.get(event.order_id)
            order.status = "closed"
            repo.add(order)
            seen.append(event.order_id)

    domain, _ = shop_domain(backend, Closer, model=model, event_processing="async")

    def prepare() -> None:
        for i in range(n):
            domain.process(model.Place(name=f"order {i}"))
        seen.clear()

    return domain, Operation(lambda _: drain(domain, seen, n), prepare)
