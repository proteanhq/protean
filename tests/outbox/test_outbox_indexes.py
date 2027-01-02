from datetime import UTC

import pytest
from sqlalchemy import inspect

from protean.core.index import Index
from protean.domain import Domain
from protean.exceptions import ValidationError
from protean.utils.outbox import (
    OUTBOX_INDEXES,
    Outbox,
    OutboxStatus,
)
from protean.utils.query import Q
from protean.utils.reflection import declared_fields
from tests.shared import provider_adapter


class TestOutboxIndexDeclarations:
    def test_declares_four_recommended_indexes(self):
        assert len(OUTBOX_INDEXES) == 4
        by_name = {(ix.name or "_".join(ix.fields)): ix for ix in OUTBOX_INDEXES}
        assert "ix_outbox_active" in by_name
        # The framework writes one event once per target broker, the internal one
        # and every external one, so message_id repeats across those rows. It
        # always writes a non-NULL target_broker, so the index still rejects a
        # second row for the same message and broker.
        assert any(
            ix.unique and ix.fields == ("message_id", "target_broker")
            for ix in OUTBOX_INDEXES
        )
        assert any(ix.fields == ("correlation_id",) for ix in OUTBOX_INDEXES)

    def test_hold_back_index_covers_the_group_and_status(self):
        hold_back = next(
            ix for ix in OUTBOX_INDEXES if ix.name == "ix_outbox_hold_back"
        )
        assert hold_back.fields == (
            "target_broker",
            "stream_category",
            "partition_key",
            "status",
        )
        assert not hold_back.unique
        assert hold_back.where is None

    def test_active_index_is_partial_and_follows_the_claim_order(self):
        active = next(ix for ix in OUTBOX_INDEXES if ix.name == "ix_outbox_active")
        assert active.fields == ("status", "priority", "created_at", "sequence_number")
        assert active.desc == ("priority",)
        assert active.where == Q(
            status__in=[OutboxStatus.PENDING.value, OutboxStatus.FAILED.value]
        )

    def test_all_entries_are_index_instances(self):
        assert all(isinstance(ix, Index) for ix in OUTBOX_INDEXES)


@pytest.mark.sqlite
@pytest.mark.no_test_domain
class TestOutboxIndexCreation:
    def test_outbox_table_has_recommended_indexes(self):
        domain = Domain(name="OutboxIndexes")
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": "sqlite:///:memory:",
        }
        domain.config["outbox"]["enabled"] = True
        domain.config["server"] = {"default_subscription_type": "stream"}
        domain.init(traverse=False)

        with domain.domain_context():
            repo = domain._get_outbox_repo("default")
            # The _dao property registers the outbox table for create_all.
            repo._dao
            provider = provider_adapter(domain, "default")
            provider._metadata.create_all(provider._engine)

            insp = inspect(provider._engine)
            indexes = {i["name"]: i for i in insp.get_indexes("outbox")}
            assert {
                "ix_outbox_active",
                "ix_outbox_correlation_id",
                "ix_outbox_hold_back",
                "uq_outbox_message_id_target_broker",
            } <= set(indexes)
            assert indexes["ix_outbox_active"]["column_names"] == [
                "status",
                "priority",
                "created_at",
                "sequence_number",
            ]
            assert not indexes["ix_outbox_correlation_id"]["unique"]

            columns = {c["name"]: c for c in insp.get_columns("outbox")}
            assert columns["target_broker"]["nullable"] is False


@pytest.mark.sqlite
@pytest.mark.no_test_domain
class TestOutboxDualWriteUniqueness:
    def _sample_metadata(self):
        from datetime import datetime

        from protean.utils.eventing import DomainMeta, MessageHeaders, Metadata

        return Metadata(
            headers=MessageHeaders(
                id="identity::customer-abc-0.1",
                type="CustomerRegistered",
                stream="identity::customer-abc",
                time=datetime.now(UTC),
            ),
            domain=DomainMeta(
                fqn="identity.CustomerRegistered",
                kind="event",
                origin_stream="identity::customer-abc",
                version="1.0",
                sequence_id="1",
            ),
        )

    def test_same_message_id_persists_once_per_target_broker(self, tmp_path):
        from protean.utils.outbox import Outbox

        # An in-memory SQLite database belongs to one connection. A file keeps
        # the table across sessions and connections.
        db_path = tmp_path / "dual_write.db"
        domain = Domain(name="OutboxDualWrite")
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": f"sqlite:///{db_path}",
        }
        domain.config["outbox"]["enabled"] = True
        domain.config["server"] = {"default_subscription_type": "stream"}
        domain.init(traverse=False)

        with domain.domain_context():
            repo = domain._get_outbox_repo("default")
            # The _dao property registers the outbox table for create_all.
            repo._dao
            provider = provider_adapter(domain, "default")
            provider._metadata.create_all(provider._engine)

            metadata = self._sample_metadata()
            shared_message_id = metadata.headers.id

            for broker in ("default", "global"):
                repo.add(
                    Outbox.create_message(
                        message_id=shared_message_id,
                        stream_name="identity::customer-abc",
                        message_type="CustomerRegistered",
                        data={"customer_id": "abc"},
                        metadata=metadata,
                        target_broker=broker,
                    )
                )

            rows = repo._dao.query.filter(message_id=shared_message_id).all().items
            assert len(rows) == 2
            assert {r.target_broker for r in rows} == {"default", "global"}

    def test_same_message_id_same_broker_is_rejected(self, tmp_path):
        """The composite unique index holds in single-broker mode because ``target_broker`` is never NULL."""
        from sqlalchemy.exc import IntegrityError

        from protean.core.unit_of_work import UnitOfWork
        from protean.exceptions import TransactionError
        from protean.utils.outbox import Outbox

        db_path = tmp_path / "idempotency.db"
        domain = Domain(name="OutboxIdempotency")
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": f"sqlite:///{db_path}",
        }
        domain.config["outbox"]["enabled"] = True
        domain.config["server"] = {"default_subscription_type": "stream"}
        domain.init(traverse=False)

        with domain.domain_context():
            repo = domain._get_outbox_repo("default")
            # The _dao property registers the outbox table for create_all.
            repo._dao
            provider = provider_adapter(domain, "default")
            provider._metadata.create_all(provider._engine)

            metadata = self._sample_metadata()

            def _row():
                return Outbox.create_message(
                    message_id=metadata.headers.id,
                    stream_name="identity::customer-abc",
                    message_type="CustomerRegistered",
                    data={"customer_id": "abc"},
                    metadata=metadata,
                    target_broker="default",
                )

            # repo.add enrolls the row in a UnitOfWork that persists on commit.
            # Each add gets its own UnitOfWork, so the INSERT and its unique
            # check run at a known point.
            with UnitOfWork():
                repo.add(_row())

            # The UnitOfWork wraps the UNIQUE violation in a TransactionError.
            with pytest.raises((TransactionError, IntegrityError, ValidationError)):
                with UnitOfWork():
                    repo.add(_row())


class TestTargetBrokerNotNull:
    def _metadata(self):
        from datetime import datetime

        from protean.utils.eventing import DomainMeta, MessageHeaders, Metadata

        return Metadata(
            headers=MessageHeaders(
                id="identity::customer-abc-0.1",
                type="CustomerRegistered",
                stream="identity::customer-abc",
                time=datetime.now(UTC),
            ),
            domain=DomainMeta(fqn="identity.X", kind="event", version="1.0"),
        )

    def test_null_target_broker_is_refused(self):
        """The v0.19 migration guide gives the ``UPDATE`` for a row that holds NULL."""
        with pytest.raises(ValidationError) as error:
            Outbox(
                message_id="m2",
                stream_name="s",
                type="T",
                data={},
                metadata_=self._metadata(),
                status="pending",
                target_broker=None,
            )
        assert list(error.value.messages) == ["target_broker"]

    def test_target_broker_field_is_required(self):
        """A required field maps to a NOT NULL column in the SQL adapter."""
        assert declared_fields(Outbox)["target_broker"].required is True
