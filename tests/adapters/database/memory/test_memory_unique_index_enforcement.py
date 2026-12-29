"""The memory store renders no DDL, so its DAO repeats the check that a unique index does.

Relational adapters get the check from DDL. The memory DAO raises
``ValidationError`` to match the error that they raise.
"""

import pytest

from protean import Aggregate, DatabaseModel, Index, ValueObject
from protean.exceptions import ValidationError
from protean.fields import field
from protean.utils.query import Q


class Account(Aggregate, indexes=[Index("email", unique=True)]):
    email: str | None = field(max_length=100, default=None)
    name: str | None = field(max_length=50, default=None)
    counter: int = 0


class Message(
    Aggregate,
    indexes=[Index("message_id", "target_broker", unique=True)],
):
    message_id: str | None = field(max_length=50, default=None)
    target_broker: str | None = field(max_length=50, default=None)


class Session(Aggregate, indexes=[Index("token", unique=True)]):
    token: str | None = field(max_length=50, default=None)


class Job(Aggregate, indexes=[Index("status")]):
    status: str | None = field(max_length=20, default=None)


class AccountWithPartialUniqueIndex(
    Aggregate,
    indexes=[Index("email", unique=True, where=Q(("status", "active")))],
):
    email: str | None = field(max_length=100, default=None)
    status: str | None = field(max_length=10, default=None)


class AccountWithStoredEmail(Aggregate, indexes=[Index("email", unique=True)]):
    email: str | None = field(max_length=100, default=None)


class AccountWithStoredEmailModel(
    DatabaseModel, part_of=AccountWithStoredEmail, database_type="memory"
):
    email = "email_address"


class Balance(ValueObject):
    currency: str | None = field(max_length=3, default=None)
    amount: int | None = None


class AccountWithUniqueBalance(
    Aggregate,
    indexes=[Index("balance__currency", "balance__amount", unique=True)],
):
    balance: Balance | None = None


class AccountWithUniqueCurrency(
    Aggregate, indexes=[Index("balance__currency", unique=True)]
):
    balance: Balance | None = None


class AccountWithUniqueLevel(Aggregate, indexes=[Index("level__in", unique=True)]):
    level__in: int | None = None


class AccountWithRawIndex(Aggregate, indexes=[Index("email", unique=True)]):
    email: str | None = field(max_length=100, default=None)


class AccountWithRawIndexModel(
    DatabaseModel,
    part_of=AccountWithRawIndex,
    schema_name="account",
    indexes=[Index.from_sql("postgresql", "CREATE INDEX ix_x ON account (email)")],
):
    pass


def test_duplicate_insert_on_single_column_unique_index_is_rejected(test_domain):
    test_domain.register(Account)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Account)._dao

    dao.save(Account(email="a@example.com", name="First"))

    with pytest.raises(ValidationError) as exc:
        dao.save(Account(email="a@example.com", name="Second"))

    assert "email" in exc.value.messages
    assert "is already present" in exc.value.messages["email"][0]


def test_distinct_values_on_unique_index_are_accepted(test_domain):
    test_domain.register(Account)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Account)._dao

    dao.save(Account(email="a@example.com"))
    dao.save(Account(email="b@example.com"))

    assert dao.query.all().total == 2


def test_duplicate_insert_on_composite_unique_index_is_rejected(test_domain):
    test_domain.register(Message)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Message)._dao

    dao.save(Message(message_id="m1", target_broker="default"))

    with pytest.raises(ValidationError) as exc:
        dao.save(Message(message_id="m1", target_broker="default"))

    assert "message_id_target_broker" in exc.value.messages
    assert "is already present" in exc.value.messages["message_id_target_broker"][0]


def test_composite_unique_index_allows_partial_overlap(test_domain):
    test_domain.register(Message)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Message)._dao

    # Mirrors the outbox fan-out: one message_id routed to two brokers.
    dao.save(Message(message_id="m1", target_broker="default"))
    dao.save(Message(message_id="m1", target_broker="external"))

    assert dao.query.all().total == 2


def test_nulls_are_distinct_on_unique_index(test_domain):
    """A unique index over a NULL value never collides (SQL NULL semantics)."""
    test_domain.register(Session)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Session)._dao

    dao.save(Session())
    dao.save(Session())

    assert dao.query.all().total == 2


def test_non_unique_index_is_not_enforced(test_domain):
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
    test_domain.register(AccountWithPartialUniqueIndex)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(AccountWithPartialUniqueIndex)._dao

    dao.save(AccountWithPartialUniqueIndex(email="a@example.com", status="active"))
    dao.save(AccountWithPartialUniqueIndex(email="a@example.com", status="inactive"))

    assert dao.query.all().total == 2


def test_update_to_colliding_value_is_rejected(test_domain):
    test_domain.register(Account)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Account)._dao

    dao.save(Account(email="a@example.com"))
    second = dao.save(Account(email="b@example.com"))

    with pytest.raises(ValidationError):
        dao.update(second, email="a@example.com")


def test_resaving_unchanged_row_does_not_collide_with_itself(test_domain):
    test_domain.register(Account)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Account)._dao

    account = dao.save(Account(email="a@example.com"))
    # Re-save the same row with an updated non-indexed field — the row's own
    # index entry must be excluded from the collision check.
    updated = dao.update(account, counter=1)

    assert updated.counter == 1
    assert dao.query.all().total == 1


def test_unique_index_resolves_a_stored_name(test_domain):
    test_domain.register(AccountWithStoredEmail)
    test_domain.register(AccountWithStoredEmailModel)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(AccountWithStoredEmail)._dao

    dao.save(AccountWithStoredEmail(email="a@example.com"))

    # Records are keyed by "email_address"; enforcement must still find the
    # collision when the index declares the field name "email".
    with pytest.raises(ValidationError):
        dao.save(AccountWithStoredEmail(email="a@example.com"))


def test_composite_unique_index_over_value_object_attributes(test_domain):
    """A unique index over two paths into a value object refuses a second equal pair."""
    test_domain.register(Balance)
    test_domain.register(AccountWithUniqueBalance)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(AccountWithUniqueBalance)._dao

    dao.save(AccountWithUniqueBalance(balance=Balance(currency="USD", amount=100)))
    dao.save(AccountWithUniqueBalance(balance=Balance(currency="USD", amount=200)))

    with pytest.raises(ValidationError):
        dao.save(AccountWithUniqueBalance(balance=Balance(currency="USD", amount=100)))


def test_a_unique_index_over_one_path_names_the_path_in_its_message(test_domain):
    test_domain.register(AccountWithUniqueCurrency)

    test_domain.init(traverse=False)
    repo = test_domain.repository_for(AccountWithUniqueCurrency)

    repo.add(AccountWithUniqueCurrency(balance=Balance(currency="USD", amount=1)))
    with pytest.raises(ValidationError) as err:
        repo.add(AccountWithUniqueCurrency(balance=Balance(currency="USD", amount=2)))

    assert err.value.messages == {
        "balance_currency": [
            (
                "AccountWithUniqueCurrency with (balance__currency) ('USD') is "
                "already present."
            )
        ]
    }


def test_a_unique_index_over_a_field_with_two_underscores_keys_the_error_by_its_name(
    test_domain,
):
    test_domain.register(AccountWithUniqueLevel)
    test_domain.init(traverse=False)
    repo = test_domain.repository_for(AccountWithUniqueLevel)

    repo.add(AccountWithUniqueLevel(level__in=1))
    with pytest.raises(ValidationError) as err:
        repo.add(AccountWithUniqueLevel(level__in=1))

    assert list(err.value.messages) == ["level__in"]


def test_raw_index_is_skipped(test_domain):
    test_domain.register(AccountWithRawIndex)
    test_domain.register(AccountWithRawIndexModel)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(AccountWithRawIndex)._dao

    # The RawIndex has no `unique`/`fields`; the write path must not choke on it,
    # while the real unique index still rejects the duplicate.
    dao.save(AccountWithRawIndex(email="a@example.com"))
    with pytest.raises(ValidationError):
        dao.save(AccountWithRawIndex(email="a@example.com"))


def test_update_all_bypasses_unique_index_enforcement(test_domain):
    """Documents the scope boundary: bulk `update_all` is not guarded.

    Row-at-a-time `insert`/`update` (behind `repository.add`/`save`) enforce
    unique indexes; the low-level bulk escape hatch deliberately does not.
    """
    test_domain.register(Account)

    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Account)._dao

    dao.save(Account(email="a@example.com"))
    dao.save(Account(email="b@example.com"))

    updated = dao.update_all(Q(("email", "b@example.com")), {"email": "a@example.com"})
    assert updated == 1
    assert dao.query.filter(email="a@example.com").all().total == 2
