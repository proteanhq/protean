"""Fixture: a database model converts projections as well as aggregates."""

from typing import Any

from protean.core.database_model import BaseDatabaseModel
from protean.domain import Domain
from protean.fields import Identifier, String
from protean.port.database import DatabasePort

domain = Domain(name="Strict")


@domain.aggregate
class Order:
    reference: str | None = String()


@domain.projection
class Summary:
    summary_id: str = Identifier(identifier=True)
    title: str | None = String()


class SummaryModel(BaseDatabaseModel):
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
