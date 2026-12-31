"""Fixture: the annotation and the field call check each other."""

from protean import Aggregate
from protean.domain import Domain
from protean.fields import Reference, String

domain = Domain(name="Strict")


class Customer(Aggregate, domain=domain):
    name: str


class Order(Aggregate, domain=domain):
    count: int = String(required=True)  # E: assignment
    name: str = String()  # E: assignment
    customer: Customer = Reference(Customer)  # E: assignment
    ok: str | None = String()
