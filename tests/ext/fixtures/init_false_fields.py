"""Fixture: an ``init=False`` field is not a constructor keyword.

A call that passes the field is an error, and a call that omits it is not.
"""

from enum import Enum
from typing import Any

import protean.fields as pf
from protean import Aggregate
from protean.fields import field

FLAG = False


class helpers:
    @staticmethod
    def field(**kwargs: Any) -> Any: ...


def userfield(**kwargs: Any) -> Any: ...


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


class Order(Aggregate):
    name: str = field(max_length=50)
    status: OrderStatus = field(default=OrderStatus.DRAFT, init=False, transitions={OrderStatus.DRAFT: [OrderStatus.PLACED]})  # fmt: skip


Order(name="a", status=OrderStatus.PLACED)  # class form passes
Order(name="a")  # class form omits


class Shipment(Order):
    carrier: str = field(max_length=50)


Shipment(carrier="x", name="a", status=OrderStatus.PLACED)  # subclass passes
Shipment(carrier="x", name="a")  # subclass omits


class Redeclared(Order):
    name: str = field(max_length=50, init=False, default="a")


Redeclared(name="b")  # redeclared passes


class Restored(Redeclared):
    name: str = field(max_length=50)


Restored(name="b")  # restored keeps


class Extended(Redeclared):
    extra: str = field(max_length=50)


Extended(extra="e", name="b")  # grandchild passes


class Labelled(Aggregate):
    label: str = field(max_length=50)
    status: OrderStatus = field(default=OrderStatus.DRAFT)


class Combined(Order, Labelled):
    pass


Combined(name="a", label="a", status=OrderStatus.PLACED)  # nearest parent passes


class Kept(Aggregate):
    label: str = field(max_length=50, init=True)
    note: str = field(max_length=50)
    flagged: str = field(max_length=50, init=FLAG, default="a")
    other: str = helpers.field(init=False)


Kept(label="a", note="b", flagged="c", other="d")  # kept keywords


class Bound(Aggregate):
    field = staticmethod(userfield)
    note: str = field(init=False)


Bound(note="a")  # class binding keeps


class Qualified(Aggregate):
    code: str = pf.field(max_length=50, init=False, default="a")


Qualified(code="b")  # qualified passes


class Stamped(Aggregate):
    id: str = field(identifier=True, init=False, default="x", max_length=50)


Stamped(id="y")  # identifier passes


class StampedChild(Stamped):
    note: str = field(max_length=50)


StampedChild(id="y")  # inherited identifier passes
StampedChild(note="y")  # inherited identifier omits


class SelfNamed(Aggregate):
    field: str = field(init=False, default="x")


SelfNamed(field="y")  # own name passes


class BoundQualified(Aggregate):
    pf = helpers
    note: str = pf.field(init=False)


BoundQualified(note="a")  # qualified class binding keeps


class DeclaredOnly(Aggregate):
    field: Any
    status: str = field(init=False, default="x")


DeclaredOnly(field="a", status="y")  # annotation-only name passes


class ImportedInClass(Aggregate):
    from types import SimpleNamespace as field

    note: Any = field(init=False)


ImportedInClass(note="a")  # class import keeps


class ModuleImportedInClass(Aggregate):
    import dataclasses as pf

    note: Any = pf.field(init=False)


ModuleImportedInClass(note="a")  # class module import keeps
