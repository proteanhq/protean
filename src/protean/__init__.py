"""Protean, a framework for domain-driven design, CQRS and event sourcing."""

__version__ = "0.18.0"

# The element modules import each other through ``protean.domain``, which has
# to load first.
from .domain import Domain  # isort: split

from .core.aggregate import Aggregate, apply, atomic_change
from .core.application_service import ApplicationService, use_case
from .core.command import Command
from .core.command_handler import CommandHandler
from .core.database_model import DatabaseModel
from .core.domain_service import DomainService
from .core.entity import Entity, invariant
from .core.event import Event
from .core.event_handler import EventHandler
from .core.event_sourced_repository import EventSourcedRepository
from .core.index import Index
from .core.process_manager import ProcessManager
from .core.projection import Projection
from .core.projector import Projector, on
from .core.query import Query
from .core.query_handler import QueryHandler
from .core.queryset import QuerySet, ReadOnlyQuerySet, Record
from .core.repository import Repository
from .core.subscriber import Subscriber
from .core.unit_of_work import UnitOfWork
from .core.upcaster import Upcaster
from .core.value_object import ValueObject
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
]
