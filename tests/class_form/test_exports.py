"""The ``protean`` module exports a base class for every element kind."""

import protean
from protean import (
    Aggregate,
    ApplicationService,
    Command,
    CommandHandler,
    DatabaseModel,
    DomainService,
    Entity,
    Event,
    EventHandler,
    EventSourcedRepository,
    ProcessManager,
    Projection,
    Projector,
    Query,
    QueryHandler,
    Repository,
    Subscriber,
    Upcaster,
    ValueObject,
)
from protean.core.aggregate import BaseAggregate
from protean.core.application_service import BaseApplicationService
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.database_model import BaseDatabaseModel
from protean.core.domain_service import BaseDomainService
from protean.core.entity import BaseEntity
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.event_sourced_repository import BaseEventSourcedRepository
from protean.core.process_manager import BaseProcessManager
from protean.core.projection import BaseProjection
from protean.core.projector import BaseProjector
from protean.core.projector import on as projector_on
from protean.core.query import BaseQuery
from protean.core.query_handler import BaseQueryHandler
from protean.core.repository import BaseRepository
from protean.core.subscriber import BaseSubscriber
from protean.core.upcaster import BaseUpcaster
from protean.core.value_object import BaseValueObject


def test_the_full_import_line_gives_every_element_base():
    assert Aggregate is BaseAggregate
    assert ApplicationService is BaseApplicationService
    assert Command is BaseCommand
    assert CommandHandler is BaseCommandHandler
    assert DatabaseModel is BaseDatabaseModel
    assert DomainService is BaseDomainService
    assert Entity is BaseEntity
    assert Event is BaseEvent
    assert EventHandler is BaseEventHandler
    assert EventSourcedRepository is BaseEventSourcedRepository
    assert ProcessManager is BaseProcessManager
    assert Projection is BaseProjection
    assert Projector is BaseProjector
    assert Query is BaseQuery
    assert QueryHandler is BaseQueryHandler
    assert Repository is BaseRepository
    assert Subscriber is BaseSubscriber
    assert Upcaster is BaseUpcaster
    assert ValueObject is BaseValueObject


def test_the_projector_on_decorator_is_exported():
    assert protean.on is projector_on
    assert "on" in protean.__all__
