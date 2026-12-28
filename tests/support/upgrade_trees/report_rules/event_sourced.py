from datetime import datetime
from typing import Annotated, Any, ClassVar
from uuid import uuid4

from elsewhere import Mixin

from protean import Aggregate, Entity, ValueObject, apply
from protean.core.aggregate import apply as on
from protean.fields import (
    Auto,
    DateTime,
    HasMany,
    HasOne,
    Identifier,
    List,
    Reference,
    String,
    auto,
    field,
    timestamp,
)


class Address(ValueObject):
    city: str


class Line(Entity, part_of="Ledger"):
    sku: str


class Old(Aggregate, event_sourced=True):
    name = String(required=True)
    owner = String(required=True)  # EVENT_SOURCED_FIELD_NOT_APPLIED
    alias = String()
    nickname = String(required=True)  # EVENT_SOURCED_FIELD_NOT_APPLIED
    status = String(required=True, default="open")
    label = String(default=lambda: "x")  # EVENT_SOURCED_FIELD_NOT_APPLIED
    colours = List(default=["red"])  # EVENT_SOURCED_FIELD_NOT_APPLIED
    shades = List(default=[])
    tags = List()
    codes = List(required=True)  # EVENT_SOURCED_FIELD_NOT_APPLIED
    serial = Auto()  # EVENT_SOURCED_FIELD_NOT_APPLIED
    key = Identifier(identifier=True, max_length=9)  # EVENT_SOURCED_FIELD_NOT_APPLIED
    made_at = DateTime(auto_now_add=True)
    account = Reference("Account", required=True)
    parent = Reference("Account", required=True)  # EVENT_SOURCED_FIELD_NOT_APPLIED
    lines = HasMany(Line)
    head = HasOne(Line, required=True)

    @apply
    def opened(self, event):
        self.name = event.name
        self.account_id = event.account_id
        print(self.owner)
        event.owner = self.name

    def rename(self, owner):
        self.owner = owner


class Account(Aggregate):
    owner = String(required=True)


class New(Aggregate, is_event_sourced=True):
    ledger_id: str = auto(identifier=True, max_length=9)
    owner: str  # EVENT_SOURCED_FIELD_NOT_APPLIED
    first: str
    second: str
    third: str
    fourth: str
    nickname: str | None = None
    note: "str | None"
    anything: Any
    status: str = "open"
    level: str = field(default="low")
    tags: list[str] = field(default_factory=list)
    code: str = field(default_factory=lambda: 1)  # EVENT_SOURCED_FIELD_NOT_APPLIED
    token: str = field(default_factory=uuid4)  # EVENT_SOURCED_FIELD_NOT_APPLIED
    serial: str = auto()  # EVENT_SOURCED_FIELD_NOT_APPLIED
    address: Address  # EVENT_SOURCED_FIELD_NOT_APPLIED
    lines: list[Line] = field(default_factory=list)
    others: list[Line]
    head: Line  # EVENT_SOURCED_FIELD_NOT_APPLIED
    tail: "Line"  # EVENT_SOURCED_FIELD_NOT_APPLIED
    last: Line | None = None
    limit: ClassVar[int]
    shared: Annotated[str, field(default="x")]
    made_at: datetime = timestamp(on="create")
    _secret: str

    @on
    async def opened(this, event):
        this.ledger_id = event.ledger_id
        this.first, this.second = event.names
        this.third: str = event.third
        setattr(this, "fourth", event.fourth)


class Base(Aggregate, abstract=True):
    region: str  # EVENT_SOURCED_FIELD_NOT_APPLIED
    branch: str

    @apply
    def moved(self, event):
        self.branch = event.branch


class East(Base, event_sourced=True):
    pass


class West(Base, event_sourced=True):
    pass


class Outside(Mixin, Aggregate, event_sourced=True):
    owner: str


class Switched(Aggregate, event_sourced=False):
    owner: str


class Abstract(Aggregate, abstract=True, event_sourced=True):
    owner: str
