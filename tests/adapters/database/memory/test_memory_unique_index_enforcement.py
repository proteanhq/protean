"""The memory store renders no DDL, so its DAO repeats the check that a unique index does.

Relational adapters get the check from DDL. The memory DAO raises
``ValidationError`` to match the error that they raise.
"""

import pytest

from protean import Aggregate, DatabaseModel, Index, ValueObject
from protean.exceptions import ValidationError
from protean.fields import Integer, String
from protean.fields import ValueObject as ValueObjectField
from protean.utils.query import Q


def test_duplicate_insert_on_single_column_unique_index_is_rejected(test_domain):
    class Account(Aggregate, indexes=[Index("email", unique=True)]):
        email = String(max_length=100)
        name = String(max_length=50)

    test_domain.register(Account)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Account)._dao

    dao.save(Account(email="a@example.com", name="First"))

    with pytest.raises(ValidationError) as exc:
        dao.save(Account(email="a@example.com", name="Second"))

    assert "email" in exc.value.messages
    assert "is already present" in exc.value.messages["email"][0]


def test_distinct_values_on_unique_index_are_accepted(test_domain):
    class Account(Aggregate, indexes=[Index("email", unique=True)]):
        email = String(max_length=100)

    test_domain.register(Account)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Account)._dao

    dao.save(Account(email="a@example.com"))
    dao.save(Account(email="b@example.com"))

    assert dao.query.all().total == 2


def test_duplicate_insert_on_composite_unique_index_is_rejected(test_domain):
    class Message(
        Aggregate,
        indexes=[Index("message_id", "target_broker", unique=True)],
    ):
        message_id = String(max_length=50)
        target_broker = String(max_length=50)

    test_domain.register(Message)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Message)._dao

    dao.save(Message(message_id="m1", target_broker="default"))

    with pytest.raises(ValidationError) as exc:
        dao.save(Message(message_id="m1", target_broker="default"))

    assert "message_id_target_broker" in exc.value.messages
    assert "is already present" in exc.value.messages["message_id_target_broker"][0]


def test_composite_unique_index_allows_partial_overlap(test_domain):
    class Message(
        Aggregate,
        indexes=[Index("message_id", "target_broker", unique=True)],
    ):
        message_id = String(max_length=50)
        target_broker = String(max_length=50)

    test_domain.register(Message)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Message)._dao

    # Mirrors the outbox fan-out: one message_id routed to two brokers.
    dao.save(Message(message_id="m1", target_broker="default"))
    dao.save(Message(message_id="m1", target_broker="external"))

    assert dao.query.all().total == 2


def test_nulls_are_distinct_on_unique_index(test_domain):
    """A unique index over a NULL value never collides (SQL NULL semantics)."""

    class Session(Aggregate, indexes=[Index("token", unique=True)]):
        token = String(max_length=50)

    test_domain.register(Session)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Session)._dao

    dao.save(Session())
    dao.save(Session())

    assert dao.query.all().total == 2


def test_non_unique_index_is_not_enforced(test_domain):
    class Job(Aggregate, indexes=[Index("status")]):
        status = String(max_length=20)

    test_domain.register(Job)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Job)._dao

    dao.save(Job(status="pending"))
    dao.save(Job(status="pending"))

    assert dao.query.all().total == 2


def test_partial_unique_index_is_not_enforced(test_domain):
    """A partial (`where=`) unique index is advisory on the memory provider.

    Enforcing it globally would reject rows that a SQL backend accepts because
    the predicate excludes them from the constraint.
    """

    class Account(
        Aggregate,
        indexes=[Index("email", unique=True, where=Q(("status", "active")))],
    ):
        email = String(max_length=100)
        status = String(max_length=10)

    test_domain.register(Account)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Account)._dao

    dao.save(Account(email="a@example.com", status="active"))
    dao.save(Account(email="a@example.com", status="inactive"))

    assert dao.query.all().total == 2


def test_update_to_colliding_value_is_rejected(test_domain):
    class Account(Aggregate, indexes=[Index("email", unique=True)]):
        email = String(max_length=100)

    test_domain.register(Account)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Account)._dao

    dao.save(Account(email="a@example.com"))
    second = dao.save(Account(email="b@example.com"))

    with pytest.raises(ValidationError):
        dao.update(second, email="a@example.com")


def test_resaving_unchanged_row_does_not_collide_with_itself(test_domain):
    class Account(Aggregate, indexes=[Index("email", unique=True)]):
        email = String(max_length=100)
        counter = Integer(default=0)

    test_domain.register(Account)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Account)._dao

    account = dao.save(Account(email="a@example.com"))
    # Re-save the same row with an updated non-indexed field — the row's own
    # index entry must be excluded from the collision check.
    updated = dao.update(account, counter=1)

    assert updated.counter == 1
    assert dao.query.all().total == 1


def test_unique_index_resolves_referenced_as_attribute(test_domain):
    class Account(Aggregate, indexes=[Index("email", unique=True)]):
        email = String(max_length=100, referenced_as="email_address")

    test_domain.register(Account)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Account)._dao

    dao.save(Account(email="a@example.com"))

    # Records are keyed by "email_address"; enforcement must still find the
    # collision when the index declares the field name "email".
    with pytest.raises(ValidationError):
        dao.save(Account(email="a@example.com"))


def test_composite_unique_index_over_value_object_attributes(test_domain):
    """Index fields that are value-object shadow attributes resolve correctly.

    The declared index names the stored attributes (`balance_currency`,
    `balance_amount`), which are not in `fields()` — exercising the
    `_storage_key` attribute-name fallback.
    """

    class Balance(ValueObject):
        currency = String(max_length=3)
        amount = Integer()

    test_domain.register(Balance)

    class Account(
        Aggregate,
        indexes=[Index("balance_currency", "balance_amount", unique=True)],
    ):
        balance = ValueObjectField(Balance)

    test_domain.register(Account)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Account)._dao

    dao.save(Account(balance=Balance(currency="USD", amount=100)))
    dao.save(Account(balance=Balance(currency="USD", amount=200)))

    with pytest.raises(ValidationError):
        dao.save(Account(balance=Balance(currency="USD", amount=100)))


def test_raw_index_is_skipped(test_domain):
    class Account(Aggregate, indexes=[Index("email", unique=True)]):
        email = String(max_length=100)

    test_domain.register(Account)

    class AccountModel(
        DatabaseModel,
        part_of=Account,
        indexes=[Index.from_sql("postgresql", "CREATE INDEX ix_x ON account (email)")],
    ):
        pass

    test_domain.register(AccountModel)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Account)._dao

    # The RawIndex has no `unique`/`fields`; the write path must not choke on it,
    # while the real unique index still rejects the duplicate.
    dao.save(Account(email="a@example.com"))
    with pytest.raises(ValidationError):
        dao.save(Account(email="a@example.com"))


def test_update_all_bypasses_unique_index_enforcement(test_domain):
    """Documents the scope boundary: bulk `update_all` is not guarded.

    Row-at-a-time `insert`/`update` (behind `repository.add`/`save`) enforce
    unique indexes; the low-level bulk escape hatch deliberately does not.
    """

    class Account(Aggregate, indexes=[Index("email", unique=True)]):
        email = String(max_length=100)

    test_domain.register(Account)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Account)._dao

    dao.save(Account(email="a@example.com"))
    dao.save(Account(email="b@example.com"))

    updated = dao.update_all(Q(("email", "b@example.com")), {"email": "a@example.com"})
    assert updated == 1
    assert dao.query.filter(email="a@example.com").all().total == 2
