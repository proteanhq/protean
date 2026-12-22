"""Fixture: an ``init=False`` field is not a constructor keyword.

A call that passes the field is an error, and a call that omits it is not.
"""

from enum import Enum
from typing import Any

import protean.fields as pf
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()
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


@domain.aggregate
class Invoice:
    name: str = field(max_length=50)
    status: OrderStatus = field(default=OrderStatus.DRAFT, init=False, transitions={OrderStatus.DRAFT: [OrderStatus.PLACED]})  # fmt: skip


Invoice(name="a", status=OrderStatus.PLACED)  # decorator form passes
Invoice(name="a")  # decorator form omits


@domain.aggregate
class Shipment(Invoice):
    carrier: str = field(max_length=50)


Shipment(carrier="x", status=OrderStatus.PLACED)  # subclass passes
Shipment(carrier="x", name="a")  # subclass omits


@domain.aggregate
class Redeclared(Invoice):
    name: str = field(max_length=50, init=False, default="a")


Redeclared(name="b")  # redeclared passes


@domain.aggregate
class Restored(Redeclared):
    name: str = field(max_length=50)


Restored(name="b")  # restored keeps


@domain.aggregate
class Extended(Redeclared):
    extra: str = field(max_length=50)


Extended(extra="e", name="b")  # grandchild passes


@domain.aggregate
class Labelled:
    label: str = field(max_length=50)
    status: OrderStatus = field(default=OrderStatus.DRAFT)


@domain.aggregate
class Combined(Invoice, Labelled):
    pass


Combined(label="a", status=OrderStatus.PLACED)  # nearest parent passes


@domain.aggregate
class Kept:
    label: str = field(max_length=50, init=True)
    note: str = field(max_length=50)
    flagged: str = field(max_length=50, init=FLAG, default="a")
    other: str = helpers.field(init=False)


Kept(label="a", note="b", flagged="c", other="d")  # kept keywords


@domain.aggregate
class Bound:
    field = staticmethod(userfield)
    note: str = field(init=False)


Bound(note="a")  # class binding keeps


@domain.aggregate
class Qualified:
    code: str = pf.field(max_length=50, init=False, default="a")


Qualified(code="b")  # qualified passes


@domain.aggregate
class Stamped:
    id: str = field(identifier=True, init=False, default="x", max_length=50)


Stamped(id="y")  # identifier passes


@domain.aggregate
class StampedChild(Stamped):
    note: str = field(max_length=50)


StampedChild(id="y")  # inherited identifier passes
StampedChild(note="y")  # inherited identifier omits


@domain.aggregate
class SelfNamed:
    field: str = field(init=False, default="x")


SelfNamed(field="y")  # own name passes


@domain.aggregate
class BoundQualified:
    pf = helpers
    note: str = pf.field(init=False)


BoundQualified(note="a")  # qualified class binding keeps


@domain.aggregate
class DeclaredOnly:
    field: Any
    status: str = field(init=False, default="x")


DeclaredOnly(field="a", status="y")  # annotation-only name passes


@domain.aggregate
class ImportedInClass:
    from types import SimpleNamespace as field

    note: Any = field(init=False)


ImportedInClass(note="a")  # class import keeps


@domain.aggregate
class ModuleImportedInClass:
    import dataclasses as pf

    note: Any = pf.field(init=False)


ModuleImportedInClass(note="a")  # class module import keeps
