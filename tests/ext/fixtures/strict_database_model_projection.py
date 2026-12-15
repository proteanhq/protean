"""Fixture: a database model converts projections as well as aggregates."""

from typing import Any

from protean import Aggregate, DatabaseModel, Projection
from protean.domain import Domain
from protean.fields import Identifier, String
from protean.port.database import DatabasePort

domain = Domain(name="Strict")


class Order(Aggregate, domain=domain):
    reference: str | None = String()


class Summary(Projection, domain=domain):
    summary_id: str = Identifier(identifier=True)
    title: str | None = String()


class SummaryModel(DatabaseModel, part_of=Summary, domain=domain):
    @classmethod
    def from_entity(cls, entity: Any) -> Any:
        return {}


def check(
    provider: DatabasePort, order: Order, summary: Summary, record: object
) -> None:
    model = provider.model_for(Summary)
    model.from_entity(summary)
    reveal_type(model.to_entity(record))  # R: BaseEntity | BaseProjection
    model.to_entity(record).raise_  # E: union-attr

    reveal_type(SummaryModel.to_entity(record))  # R: BaseEntity | BaseProjection

    order_model = provider.model_for(Order)
    order_model.from_entity(order)
