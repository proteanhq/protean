import pytest

from protean.utils.outbox import Outbox
from tests.shared import provider_adapter

EXPECTED_LENGTHS = {
    "message_id": 255,
    "stream_name": 255,
    "type": 255,
    "status": 32,
    "locked_by": 128,
    "correlation_id": 255,
    "causation_id": 255,
    "target_broker": 128,
}

UNBOUNDED_FIELDS = ["data", "metadata_"]


@pytest.fixture
def outbox_columns(test_domain):
    test_domain.register(Outbox)
    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Outbox)._dao
    # The autouse data-reset fixture deletes from this table, so the table has
    # to exist.
    provider = provider_adapter(test_domain, "default")
    provider._metadata.create_all(provider._engine)
    # A persistent database keeps rows from an earlier run of this module.
    dao.delete_all()
    return dao.database_model_cls.__table__.columns


@pytest.mark.sqlite
class TestOutboxColumnDDL:
    def test_string_columns_emit_bounded_varchar(self, outbox_columns):
        assert len(EXPECTED_LENGTHS) > 0
        for name, expected in EXPECTED_LENGTHS.items():
            column = outbox_columns[name]
            assert column.type.length == expected, (
                f"{name} should emit VARCHAR({expected}), "
                f"got length={column.type.length}"
            )

    def test_blob_columns_remain_unbounded(self, outbox_columns):
        assert len(UNBOUNDED_FIELDS) > 0
        for name in UNBOUNDED_FIELDS:
            assert getattr(outbox_columns[name].type, "length", None) is None

    def test_target_broker_column_is_not_null(self, outbox_columns):
        # A NULL target_broker would bypass the unique index on
        # (message_id, target_broker).
        assert outbox_columns["target_broker"].nullable is False
