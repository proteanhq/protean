"""Protean, a framework for domain-driven design, CQRS and event sourcing."""

__version__ = "0.18.0"

# The element modules import each other through ``protean.domain``, which has
# to load first.
from .domain import Domain  # isort: split

from .core.aggregate import BaseAggregate as Aggregate
from .core.aggregate import apply, atomic_change
from .core.application_service import BaseApplicationService as ApplicationService
from .core.application_service import use_case
from .core.command import BaseCommand as Command
from .core.command_handler import BaseCommandHandler as CommandHandler
from .core.database_model import BaseDatabaseModel as DatabaseModel
from .core.domain_service import BaseDomainService as DomainService
from .core.entity import BaseEntity as Entity
from .core.entity import invariant
from .core.event import BaseEvent as Event
from .core.event_handler import BaseEventHandler as EventHandler
from .core.event_sourced_repository import (
    BaseEventSourcedRepository as EventSourcedRepository,
)
from .core.index import Index
from .core.process_manager import BaseProcessManager as ProcessManager
from .core.projection import BaseProjection as Projection
from .core.projector import BaseProjector as Projector
from .core.projector import on
from .core.query import BaseQuery as Query
from .core.query_handler import BaseQueryHandler as QueryHandler
from .core.queryset import QuerySet, ReadOnlyQuerySet, Record
from .core.repository import BaseRepository as Repository
from .core.subscriber import BaseSubscriber as Subscriber
from .core.unit_of_work import UnitOfWork
from .core.upcaster import BaseUpcaster as Upcaster
from .core.value_object import BaseValueObject as ValueObject
from .core.value_object import value_object_from_entity
from .core.view import ReadView
from .domain.context import has_domain_context
from .server import Engine
from .utils import get_version
from .utils.globals import current_domain, current_uow, g
from .utils.mixins import handle, read
from .utils.processing import Priority, current_priority, processing_priority
from .utils.query import F, Q

__all__ = [
    "Aggregate",
    "ApplicationService",
    "Command",
    "CommandHandler",
    "DatabaseModel",
    "Domain",
    "DomainService",
    "Engine",
    "Entity",
    "Event",
    "EventHandler",
    "EventSourcedRepository",
    "F",
    "Index",
    "Priority",
    "ProcessManager",
    "Projection",
    "Projector",
    "Q",
    "Query",
    "QueryHandler",
    "QuerySet",
    "ReadOnlyQuerySet",
    "ReadView",
    "Record",
    "Repository",
    "Subscriber",
    "UnitOfWork",
    "Upcaster",
    "ValueObject",
    "apply",
    "atomic_change",
    "current_domain",
    "current_priority",
    "current_uow",
    "g",
    "get_version",
    "handle",
    "has_domain_context",
    "invariant",
    "on",
    "processing_priority",
    "read",
    "use_case",
    "value_object_from_entity",
]
