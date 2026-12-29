"""A Unit of Work holds the work of one domain.

While a Unit of Work of domain A is active, ``TransactionError`` is raised when
a Unit of Work starts under domain B's context, and when B's repository reads
or writes.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Entity,
    Event,
    Projection,
    Projector,
)
from protean.core.aggregate import apply
from protean.core.projector import on
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import TransactionError
from protean.fields import auto, field
from protean.utils.globals import _uow_context_stack, current_domain, current_uow
from protean.utils.mixins import handle
from protean.utils.query import Q

pytestmark = pytest.mark.no_test_domain


@dataclass
class Built:
    domain: Domain
    user_cls: type
    account_cls: type
    opened_cls: type
    listing_cls: type
    owner_cls: type
    pet_cls: type
    passport_cls: type
    add_user_cls: type
    cached_cls: type

    @property
    def users(self) -> Any:
        return self.domain.repository_for(self.user_cls)

    @property
    def accounts(self) -> Any:
        return self.domain.repository_for(self.account_cls)

    @property
    def listings(self) -> Any:
        return self.domain.repository_for(self.listing_cls)

    def new_account(self, account_id: str) -> Any:
        account = self.account_cls(id=account_id)
        account.raise_(self.opened_cls(account_id=account_id))
        return account

    def user_names(self) -> list[str]:
        """Return the committed users' names, read in this domain's own context."""
        assert _uow_context_stack.top is None
        with self.domain.domain_context():
            return sorted(user.name for user in self.users.query.all().items)

    def account_events(self, account_id: str = "acc") -> int:
        stream = f"{self.account_cls.meta_.stream_category}-{account_id}"
        with self.domain.domain_context():
            return len(self.domain.event_store.read(stream))


def _build(name: str, database: dict[str, Any]) -> Built:
    domain = Domain(name=name)
    domain.config["databases"]["default"] = database

    class User(Aggregate, domain=domain):
        name: str | None = field(max_length=50, default=None)

    class Owner(Aggregate, domain=domain):
        name: str | None = field(max_length=50, default=None)
        pets: list["Pet"] = field(default_factory=list)
        passport: "Passport | None" = None

    class Pet(Entity, domain=domain, part_of="Owner"):
        name: str | None = field(max_length=50, default=None)

    class Passport(Entity, domain=domain, part_of="Owner"):
        number: str | None = field(max_length=50, default=None)

    class AddUser(Command, domain=domain, part_of="User"):
        name: str | None = field(max_length=50, default=None)

    class UserCommands(CommandHandler, domain=domain, part_of="User"):
        @handle(AddUser)
        def add(self, command: AddUser) -> None:
            user = User(id=command.name, name=command.name)
            current_domain.repository_for(User).add(user)

    class Opened(Event, domain=domain, part_of="Account"):
        account_id: str | None = None

    class Account(Aggregate, domain=domain, event_sourced=True):
        name: str | None = field(max_length=50, default=None)

        @apply
        def opened(self, event: Opened) -> None:
            self.id = event.account_id

    class Listing(Projection, domain=domain):
        listing_id: str = auto(identifier=True)
        name: str | None = field(max_length=50, default=None)

    class CachedAccount(Projection, domain=domain, cache="default"):
        account_id: str = auto(identifier=True)

    class CachedAccounts(
        Projector, domain=domain, projector_for=CachedAccount, aggregates=[Account]
    ):
        @on(Opened)
        def on_opened(self, event: Opened) -> None:
            current_domain.cache_for(CachedAccount).add(
                CachedAccount(account_id=event.account_id)
            )

    domain.init(traverse=False)
    with domain.domain_context():
        domain.setup_database()
    return Built(
        domain,
        User,
        Account,
        Opened,
        Listing,
        Owner,
        Pet,
        Passport,
        AddUser,
        CachedAccount,
    )


@pytest.fixture(params=["memory", pytest.param("sqlite", marks=pytest.mark.sqlite)])
def make_domain(request, tmp_path):
    built: list[Built] = []

    def make(name: str) -> Built:
        database: dict[str, Any] = {"provider": "memory"}
        if request.param == "sqlite":
            path = tmp_path / f"{len(built)}.db"
            database = {"provider": "sqlite", "database_uri": f"sqlite:///{path}"}
        built.append(_build(name, database))
        return built[-1]

    yield make

    # A failed test can leave its Unit of Work on the stack.
    while _uow_context_stack.top is not None:
        _uow_context_stack.pop()
    for item in built:
        item.domain.close()


@pytest.fixture
def pair(make_domain) -> tuple[Built, Built]:
    return make_domain("DomainA"), make_domain("DomainB")


def _add_user(built: Built, name: str) -> Any:
    return built.users.add(built.user_cls(id=name, name=name))


class TestAUnitOfWorkOfAnotherDomain:
    def test_raises_at_its_start_and_names_both_domains(self, pair):
        a, b = pair
        ran = []
        inner = UnitOfWork()

        with a.domain.domain_context():
            with pytest.raises(TransactionError) as exc_info:
                with UnitOfWork():
                    _add_user(a, "a1")
                    with b.domain.domain_context():
                        with inner:
                            ran.append("body")

        assert str(exc_info.value) == (
            "Domain 'DomainB' cannot work inside a UnitOfWork started in domain "
            "'DomainA'. Run each domain's work in its own domain context, outside "
            "the other domain's UnitOfWork."
        )
        assert ran == []
        assert inner.in_progress is False
        assert a.user_names() == []
        assert b.user_names() == []

    def test_domains_sharing_a_name_raise(self, make_domain):
        first, second = make_domain("Same"), make_domain("Same")

        with first.domain.domain_context():
            with pytest.raises(TransactionError, match="'Same'"):
                with UnitOfWork():
                    with second.domain.domain_context():
                        UnitOfWork().start()

    def test_a_refused_unit_of_work_can_start_later(self, pair):
        a, b = pair
        uow = UnitOfWork()
        with a.domain.domain_context(), UnitOfWork():
            with b.domain.domain_context(), pytest.raises(TransactionError):
                uow.start()

        with b.domain.domain_context(), uow:
            _add_user(b, "b1")

        assert b.user_names() == ["b1"]

    def test_the_other_domain_first_leaves_both_databases_empty(self, pair):
        a, b = pair

        with a.domain.domain_context():
            with pytest.raises(TransactionError):
                with UnitOfWork():
                    with b.domain.domain_context():
                        with UnitOfWork():
                            _add_user(b, "b1")
                    _add_user(a, "a1")

        assert a.user_names() == []
        assert b.user_names() == []

    def test_a_unit_of_work_joined_in_one_domain_refuses_the_other(self, pair):
        """A Unit of Work reused as a nested one takes the outermost one's domain."""
        a, b = pair
        reused = UnitOfWork()
        with b.domain.domain_context(), reused:
            pass

        with a.domain.domain_context(), UnitOfWork(), reused:
            assert reused.get_session("default") is not None
            with b.domain.domain_context(), pytest.raises(TransactionError):
                reused.get_session("default")


OPERATIONS: dict[str, Callable[[Built], Any]] = {
    "add": lambda b: _add_user(b, "b1"),
    "get": lambda b: b.users.get("stored"),
    "get_or_none": lambda b: b.users.get_or_none("stored"),
    "find": lambda b: b.users.find(Q(name="stored")),
    "find_by": lambda b: b.users.find_by(name="stored"),
    "exists": lambda b: b.users.exists(Q(name="stored")),
    "query": lambda b: b.users.query.all(),
    "raw": lambda b: b.users.query.raw('{"name": "stored"}'),
    "count": lambda b: b.users._dao.query.count(),
    "dao_create": lambda b: b.users._dao.create(id="b1", name="b1"),
    "dao_save": lambda b: b.users._dao.save(b.user_cls(id="b1", name="b1")),
    "update_all": lambda b: b.users._dao.update_all(
        Q(name="stored"), {"name": "changed"}
    ),
    "delete_all": lambda b: b.users._dao.delete_all(),
    "claim": lambda b: b.users._dao.claim(Q(name="stored"), {"name": "claimed"}, 1),
    "projection_add": lambda b: b.listings.add(b.listing_cls(listing_id="1", name="x")),
    "projection_get": lambda b: b.listings.get("1"),
    "event_sourced_add": lambda b: b.accounts.add(b.new_account("acc")),
    "event_sourced_get": lambda b: b.accounts.get("stored"),
    "event_sourced_get_or_none": lambda b: b.accounts.get_or_none("stored"),
    "event_sourced_temporal_get": lambda b: b.accounts.get("stored", at_version=0),
}


class TestARepositoryOfAnotherDomain:
    @pytest.fixture(autouse=True)
    def stored(self, pair) -> None:
        _, b = pair
        with b.domain.domain_context():
            _add_user(b, "stored")
            b.accounts.add(b.new_account("stored"))

    @pytest.mark.parametrize("operation", OPERATIONS.values(), ids=OPERATIONS)
    def test_raises_before_a_session_opens(self, pair, operation):
        a, b = pair

        with a.domain.domain_context():
            with pytest.raises(TransactionError, match="'DomainB'.*'DomainA'"):
                with UnitOfWork() as uow:
                    with b.domain.domain_context():
                        try:
                            operation(b)
                        finally:
                            assert uow._sessions == {}
                            assert uow._items_to_commit() == []
                            assert not uow._written

        assert _uow_context_stack.top is None
        assert a.user_names() == []
        assert b.user_names() == ["stored"]
        assert b.account_events() == 0

    @pytest.mark.parametrize("operation", ["add", "get", "event_sourced_add"])
    def test_the_error_rolls_back_the_first_domains_rows(self, pair, operation):
        a, b = pair

        with a.domain.domain_context():
            with pytest.raises(TransactionError, match="'DomainB'.*'DomainA'"):
                with UnitOfWork():
                    _add_user(a, "a1")
                    a.users._dao.flush()
                    with b.domain.domain_context():
                        OPERATIONS[operation](b)

        assert a.user_names() == []
        assert b.user_names() == ["stored"]
        assert b.account_events() == 0

    def test_a_refused_update_leaves_the_entity_unchanged(self, pair):
        a, b = pair
        with b.domain.domain_context():
            user = b.users.get("stored")

        with a.domain.domain_context(), UnitOfWork():
            with b.domain.domain_context(), pytest.raises(TransactionError):
                b.users._dao._apply_update(user, name="changed")

        assert user.name == "stored"
        assert not user.state_.is_changed

    @pytest.mark.parametrize("rebuilds_all", [False, True])
    def test_a_refused_rebuild_keeps_the_cached_projection(self, pair, rebuilds_all):
        a, b = pair
        with b.domain.domain_context():
            b.domain.rebuild_projection(b.cached_cls)
            assert b.domain.view_for(b.cached_cls).get("stored").account_id == "stored"

        with a.domain.domain_context(), UnitOfWork():
            with b.domain.domain_context(), pytest.raises(TransactionError):
                if rebuilds_all:
                    b.domain.rebuild_all_projections()
                else:
                    b.domain.rebuild_projection(b.cached_cls)

        with b.domain.domain_context():
            assert b.domain.view_for(b.cached_cls).get("stored").account_id == "stored"

    def test_building_an_aggregate_with_child_entities_raises(self, pair):
        """The constructor reads the stored children of the new aggregate."""
        a, b = pair

        with a.domain.domain_context(), UnitOfWork():
            with b.domain.domain_context():
                with pytest.raises(TransactionError, match="'DomainB'.*'DomainA'"):
                    b.owner_cls(id="b1", name="b1")

    @pytest.mark.parametrize("has_passport", [True, False])
    def test_an_aggregate_given_its_child_entities_reads_no_children(
        self, pair, has_passport
    ):
        a, b = pair

        with a.domain.domain_context(), UnitOfWork():
            with b.domain.domain_context():
                passport = b.passport_cls(number="p1") if has_passport else None
                owner = b.owner_cls(
                    id="b1", pets=[b.pet_cls(name="rex")], passport=passport
                )

                assert [pet.name for pet in owner.pets] == ["rex"]
                assert owner.passport is passport

    @pytest.mark.parametrize("operation", ["add", "get", "event_sourced_add"])
    def test_raises_under_the_first_domains_context(self, pair, operation):
        a, b = pair

        with a.domain.domain_context():
            with pytest.raises(TransactionError, match="'DomainB'.*'DomainA'"):
                with UnitOfWork():
                    OPERATIONS[operation](b)

        assert a.user_names() == []
        assert b.user_names() == ["stored"]
        assert b.account_events() == 0

    def test_an_add_that_would_write_nothing_raises(self, pair):
        a, b = pair
        with b.domain.domain_context():
            user = b.users.get("stored")

        with a.domain.domain_context(), UnitOfWork():
            with b.domain.domain_context(), pytest.raises(TransactionError):
                b.users.add(user)

    def test_a_query_filled_before_the_unit_of_work_raises(self, pair):
        a, b = pair
        with b.domain.domain_context():
            query = b.users.query.filter(name="stored")
            assert query.total == 1

        with a.domain.domain_context(), UnitOfWork():
            with b.domain.domain_context(), pytest.raises(TransactionError):
                list(query)

    def test_outside_uow_reads_its_own_database(self, pair):
        a, b = pair

        with a.domain.domain_context(), UnitOfWork():
            with b.domain.domain_context():
                rows = b.users._dao.outside_uow().query.all().items

        assert [row.name for row in rows] == ["stored"]

    def test_an_outside_uow_read_of_an_aggregate_with_child_entities_raises(self, pair):
        """The aggregate's children are read through the open Unit of Work."""
        a, b = pair
        with b.domain.domain_context():
            owners = b.domain.repository_for(b.owner_cls)
            owners.add(b.owner_cls(id="b1", name="b1"))

        with a.domain.domain_context(), UnitOfWork():
            with b.domain.domain_context():
                with pytest.raises(TransactionError, match="'DomainB'.*'DomainA'"):
                    owners._dao.outside_uow().get("b1")


@pytest.mark.parametrize("operation", ["add", "event_sourced_add"])
def test_an_add_outside_a_unit_of_work_raises_under_another_domains_context(
    pair, operation
):
    """``add()`` starts its Unit of Work in the active domain."""
    a, b = pair

    with a.domain.domain_context():
        with pytest.raises(TransactionError) as exc_info:
            OPERATIONS[operation](b)

    assert str(exc_info.value) == (
        "A repository of domain 'DomainB' cannot add while domain 'DomainA' is "
        "active. Call add() in the repository's own domain context."
    )
    assert _uow_context_stack.top is None
    assert a.user_names() == []
    assert b.user_names() == []
    assert b.account_events() == 0


@pytest.mark.parametrize("event_sourced", [False, True])
def test_an_add_of_an_unchanged_aggregate_raises_under_another_domains_context(
    pair, event_sourced
):
    a, b = pair
    with b.domain.domain_context():
        b.accounts.add(b.new_account("acc"))
        _add_user(b, "b1")
        repository = b.accounts if event_sourced else b.users
        unchanged = repository.get("acc" if event_sourced else "b1")

    with a.domain.domain_context():
        with pytest.raises(TransactionError, match="'DomainB'.*'DomainA'"):
            repository.add(unchanged)


class TestACaughtError:
    @pytest.mark.parametrize("rolls_back", [False, True])
    def test_the_refused_entity_saves_in_its_own_unit_of_work(self, pair, rolls_back):
        a, b = pair
        user = b.user_cls(id="b1", name="b1")

        with a.domain.domain_context():
            uow = UnitOfWork()
            uow.start()
            _add_user(a, "a1")
            with b.domain.domain_context():
                # The DAO's save skips the check that the repository runs.
                with pytest.raises(TransactionError):
                    b.users._dao.save(user)
                with pytest.raises(TransactionError):
                    b.users.add(user)
            if rolls_back:
                uow.rollback()
            else:
                uow.commit()

        assert a.user_names() == ([] if rolls_back else ["a1"])
        assert b.user_names() == []
        assert user.state_.is_new

        with b.domain.domain_context(), UnitOfWork():
            b.users.add(user)
        assert b.user_names() == ["b1"]

    def test_a_rollback_leaves_an_entity_saved_after_the_refusal_alone(self, pair):
        a, b = pair
        user = b.user_cls(id="b1", name="b1")

        with a.domain.domain_context():
            uow = UnitOfWork()
            uow.start()
            with b.domain.domain_context():
                with pytest.raises(TransactionError):
                    b.users._dao.save(user)
                b.users._dao.outside_uow().save(user)
            _add_user(a, "a1")
            uow.rollback()

        assert user.state_.is_persisted
        assert b.user_names() == ["b1"]


class TestWorkThatStaysAllowed:
    def test_the_others_deferred_command_runs_in_its_own_domain(self, pair):
        a, b = pair

        with a.domain.domain_context(), UnitOfWork():
            _add_user(a, "a1")
            with b.domain.domain_context():
                b.domain.process(b.add_user_cls(name="b1"), asynchronous=True)
            assert b.users._dao.outside_uow().query.all().items == []

        assert a.user_names() == ["a1"]
        assert b.user_names() == ["b1"]

    @pytest.mark.parametrize("opens_session_first", [False, True])
    def test_the_first_domains_children_load_under_the_others_context(
        self, pair, opens_session_first
    ):
        a, b = pair
        with a.domain.domain_context():
            owners = a.domain.repository_for(a.owner_cls)
            owner = a.owner_cls(id="a1", name="a1")
            owner.pets.append(a.pet_cls(id="p1", name="Rex"))
            owner.passport = a.passport_cls(id="n1", number="42")
            owners.add(owner)

        with a.domain.domain_context(), UnitOfWork():
            if opens_session_first:
                assert a.users.query.all().items == []
            with b.domain.domain_context():
                loaded = owners.get("a1")
                assert [pet.name for pet in loaded.pets] == ["Rex"]
                assert loaded.passport.number == "42"
                pet = a.domain.repository_for(a.pet_cls)._dao.get("p1")
                assert pet.owner.name == "a1"

    def test_a_session_for_the_active_domains_proxy(self, pair):
        a, b = pair

        with a.domain.domain_context(), UnitOfWork() as uow:
            session = uow.get_session("default")
            assert uow.get_session("default", domain=current_domain) is session
            assert uow.get_session("default", domain=uow.domain) is session
            with b.domain.domain_context(), pytest.raises(TransactionError):
                uow.get_session("default", domain=current_domain)

    def test_a_nested_unit_of_work_with_no_active_domain_joins(self, pair):
        a, _ = pair

        with a.domain.domain_context():
            outer = UnitOfWork()
            outer.start()
            _add_user(a, "a1")

        with UnitOfWork():
            assert current_uow._get_current_object() is outer

        with a.domain.domain_context():
            outer.commit()
        assert a.user_names() == ["a1"]

    def test_another_domains_context_with_no_storage_call(self, pair):
        a, b = pair

        with a.domain.domain_context(), UnitOfWork():
            _add_user(a, "a1")
            with b.domain.domain_context():
                b.user_cls(id="b1", name="b1")

        assert a.user_names() == ["a1"]
        assert b.user_names() == []

    def test_one_unit_of_work_after_the_other(self, pair):
        a, b = pair

        with a.domain.domain_context(), UnitOfWork():
            _add_user(a, "a1")
        with b.domain.domain_context(), UnitOfWork():
            _add_user(b, "b1")

        assert a.user_names() == ["a1"]
        assert b.user_names() == ["b1"]

    def test_the_first_domains_repository_under_the_others_context(self, pair):
        a, b = pair

        with a.domain.domain_context(), UnitOfWork():
            with b.domain.domain_context():
                _add_user(a, "a1")

        assert a.user_names() == ["a1"]
        assert b.user_names() == []

    @pytest.mark.parametrize("rolls_back", [False, True])
    def test_a_nested_unit_of_work_of_the_same_domain_joins(self, pair, rolls_back):
        a, _ = pair

        def run() -> None:
            with a.domain.domain_context(), UnitOfWork() as outer:
                _add_user(a, "outer")
                with a.domain.domain_context(), UnitOfWork():
                    assert current_uow._get_current_object() is outer
                    _add_user(a, "inner")
                    if rolls_back:
                        raise RuntimeError("inner failed")

        if rolls_back:
            with pytest.raises(RuntimeError, match="inner failed"):
                run()
            assert a.user_names() == []
        else:
            run()
            assert a.user_names() == ["inner", "outer"]

    def test_the_others_work_after_the_commit(self, pair):
        a, b = pair

        def add_to_b() -> None:
            with b.domain.domain_context(), UnitOfWork():
                _add_user(b, "b1")

        with a.domain.domain_context(), UnitOfWork() as uow:
            _add_user(a, "a1")
            uow._after_commit.append(add_to_b)

        assert a.user_names() == ["a1"]
        assert b.user_names() == ["b1"]
