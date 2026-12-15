"""Set up, truncate and drop a domain's database tables and outbox."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from inflection import camelize

from protean.exceptions import ConfigurationError
from protean.port.event_store import EventStoreCapabilities, EventStorePort
from protean.utils import clone_class
from protean.utils.consume_idempotency import (
    PROCESSED_MESSAGE_INDEXES,
    ProcessedMessage,
    ProcessedMessageRepository,
)
from protean.utils.outbox import OUTBOX_INDEXES, Outbox, OutboxRepository

if TYPE_CHECKING:
    from protean.core.aggregate import BaseAggregate
    from protean.core.index import Index
    from protean.core.repository import BaseRepository
    from protean.domain import Domain

logger = logging.getLogger(__name__)


class InfrastructureManager:
    """Create, clear and drop a domain's tables, and build its outbox repositories.

    ``Domain.__init__()`` creates one. ``Domain.init()`` and the domain's public
    lifecycle methods call it.

    Args:
        domain: The domain whose providers it manages.
    """

    def __init__(self, domain: Domain) -> None:
        self._domain = domain
        self.outbox_repos: dict[str, BaseRepository] = {}
        self.processed_message_repos: dict[str, BaseRepository] = {}

    def _initialize_per_provider(
        self,
        base_cls: type[BaseAggregate],
        repo_cls: type[BaseRepository],
        schema_name: str,
        indexes: list[Index],
        target: dict[str, BaseRepository],
        label: str,
    ) -> None:
        """Clone and register a framework aggregate and repository per managed provider.

        Stores each repository in ``target`` by provider name. With no providers
        configured yet, it returns and the repositories are created later, on
        first use.

        Raises:
            ConfigurationError: Registration fails for a provider. The message
                names the provider.
        """
        domain = self._domain

        if not (
            hasattr(domain.databases, "_databases")
            and domain.databases._databases is not None
        ):
            logger.debug(
                "No providers configured during domain initialization. "
                "%s repositories will be created lazily.",
                label,
            )
            return

        for provider_name, provider in domain.databases._databases.items():
            if not provider._managed:
                continue
            try:
                new_cls = clone_class(
                    base_cls, f"{camelize(provider_name)}{base_cls.__name__}"
                )
                new_cls = domain._register_framework_element(
                    new_cls,
                    internal=True,
                    auto_generated=True,
                    database=provider_name,
                    indexes=indexes,
                )
                # Registration rejects ``schema_name``, and the derived name
                # follows the clone's per-provider class name. Every provider's
                # clone shares one table name.
                new_cls.meta_.schema_name = schema_name

                new_repo_cls = clone_class(
                    repo_cls, f"{camelize(provider_name)}{repo_cls.__name__}"
                )
                domain._register_framework_element(
                    new_repo_cls,
                    internal=True,
                    auto_generated=True,
                    part_of=new_cls,
                )
                domain.databases._register_repository(new_cls, new_repo_cls)

                target[provider_name] = domain.repository_for(new_cls)
            except Exception as e:
                raise ConfigurationError(
                    f"Failed to initialize {label} for provider "
                    f"'{provider_name}': {e!s}"
                ) from e

    def initialize_outbox(self) -> None:
        """Create an outbox repository for each managed provider."""
        self._initialize_per_provider(
            Outbox,
            OutboxRepository,
            "outbox",
            OUTBOX_INDEXES,
            self.outbox_repos,
            "outbox",
        )

    def get_outbox_repo(self, provider_name: str) -> BaseRepository:
        """Return a provider's outbox repository.

        The first call creates the repositories.
        """
        if not self.outbox_repos:
            self.initialize_outbox()

        return self.outbox_repos[provider_name]

    def initialize_processed_messages(self) -> None:
        """Create a ``ProcessedMessage`` repository for each managed provider.

        An ``idempotent=True`` projector or subscriber records a
        ``(message_id, handler)`` marker through it, in the same transaction as
        its writes (ADR-0017).
        """
        self._initialize_per_provider(
            ProcessedMessage,
            ProcessedMessageRepository,
            "processed_message",
            PROCESSED_MESSAGE_INDEXES,
            self.processed_message_repos,
            "consume-side idempotency",
        )

    def get_processed_message_repo(self, provider_name: str) -> BaseRepository:
        """Return a provider's ``ProcessedMessage`` repository.

        The first call creates the repositories.
        """
        if not self.processed_message_repos:
            self.initialize_processed_messages()

        return self.processed_message_repos[provider_name]

    def setup_database(self) -> None:
        """Create every missing table and leave existing tables untouched.

        The tables cover aggregates, entities, projections, the outbox and the
        consume-side idempotency marker. Databases with ``managed = false`` are
        skipped. An event store that declares ``SCHEMA_MANAGEMENT`` creates its
        tables too, even in a database with ``managed = false``.
        """
        for provider in self._domain.databases.values():
            if not provider._managed:
                continue
            provider._create_schema()
        store = self._schema_managing_event_store()
        if store is not None:
            store.create_schema()

    def _schema_managing_event_store(self) -> EventStorePort | None:
        """Return the built event store adapter when it manages its tables."""
        store = self._domain.event_store._adapter
        if store is None:
            return None
        if EventStoreCapabilities.SCHEMA_MANAGEMENT not in store.capabilities:
            return None
        return store

    def setup_outbox(self) -> None:
        """Create only outbox tables.

        Use it to move from event-store to stream subscriptions when the
        aggregate tables already exist.

        Raises:
            ConfigurationError: The outbox is not enabled.
        """
        if not self._domain.has_outbox:
            raise ConfigurationError(
                "Outbox is not enabled. Set "
                "'server.default_subscription_type = \"stream\"' "
                "in your domain configuration."
            )
        for provider in self._domain.databases.values():
            if not provider._managed:
                continue
            provider._create_schema()

    def truncate_database(self) -> None:
        """Delete all rows from every table without dropping the tables.

        Clears the event store messages table and, in managed providers, the
        tables for aggregates, entities, projections, the outbox and the
        consume-side idempotency marker. Databases with ``managed = false`` are
        skipped.
        """
        domain = self._domain

        # Providers need their table metadata before they can clear the tables.
        self.setup_database()

        for provider in domain.databases.values():
            if not provider._managed:
                continue
            provider.clear()

        domain._require_event_store().clear()

    def drop_database(self) -> None:
        """Drop all database tables of managed providers.

        Databases with ``managed = false`` are skipped. An event store that
        declares ``SCHEMA_MANAGEMENT`` drops its tables first, even in a database
        with ``managed = false``. Dropping them deletes every stored event.
        """
        store = self._schema_managing_event_store()
        if store is not None:
            store.drop_schema()
        for provider in self._domain.databases.values():
            if not provider._managed:
                continue
            provider._drop_schema()
