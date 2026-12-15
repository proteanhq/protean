"""Fixture: the annotation and the field call check each other."""

from protean import Aggregate, ValueObject
from protean.domain import Domain
from protean.fields import Integer, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain(name="Strict")


class Money(ValueObject, domain=domain):
    amount: int = Integer(required=True)


class Order(Aggregate, domain=domain):
    count: int = String(required=True)  # E: assignment
    name: str = String()  # E: assignment
    total: Money = ValueObjectField(Money)  # E: assignment
    ok: str | None = String()
