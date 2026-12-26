"""The event store checks a rebuilt aggregate once and writes a snapshot only from one that passes."""

import logging
from datetime import UTC, datetime
from uuid import UUID

import pytest

from protean import Aggregate, Entity, Event, invariant
from protean.core.aggregate import apply
from protean.exceptions import ValidationError
from protean.fields import HasMany, Identifier, Reference, String, field
from protean.utils import fqn
from protean.utils.eventing import (
    DomainMeta,
    MessageEnvelope,
    MessageHeaders,
    Metadata,
)

pytestmark = pytest.mark.eventstore

AFTER_REPLAY = (
    "holds `None` after the last event, and the field does not accept `None`. "
    "The creation event must carry it, and its `@apply` method must set it"
)

calls: list[str] = []


class Opened(Event, part_of="Account"):
    account_id = Identifier(required=True)
    owner = String()


class LimitSet(Event, part_of="Account"):
    account_id = Identifier(required=True)
    limit: int


class Account(Aggregate, event_sourced=True):
    owner = String(required=True)
    limit: int = 10
    retries: int = 3

    @invariant.pre
    def count_pre(self):
        calls.append("pre")

    @invariant.post
    def limit_is_at_least_five(self):
        calls.append("post")
        if self.limit < 5:
            raise ValidationError({"limit": ["is below 5"]})

    @apply
    def opened(self, event: Opened) -> None:
        self.id = event.account_id
        if event.owner:
            self.owner = event.owner

    @apply
    def limit_set(self, event: LimitSet) -> None:
        self.limit = event.limit


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (Account, Opened, LimitSet):
        test_domain.register(element)
    test_domain.init(traverse=False)
    calls.clear()


def _write(test_domain, *events, start=0):
    """Append ``events`` to the stream of their account without the checks of ``raise_()``.

    ``start`` is the position of the first one.
    """
    category = Account.meta_.stream_category
    for position, event in enumerate(events, start=start):
        stream = f"{category}-{event.account_id}"
        event_id = f"{stream}-{position + 1}"
        test_domain.event_store.append(
            type(event)._rebuild_from_values(
                **event.payload,
                _expected_version=position - 1,
                _metadata=Metadata(
                    headers=MessageHeaders(
                        id=event_id,
                        type=type(event).__type__,
                        stream=stream,
                        time=datetime.now(UTC),
                    ),
                    envelope=MessageEnvelope.build(event.payload),
                    domain=DomainMeta(
                        kind="EVENT",
                        fqn=fqn(type(event)),
                        stream_category=category,
                        version=type(event).__version__,
                        sequence_id=str(position + 1),
                        asynchronous=False,
                    ),
                ),
            )
        )


def _limits(*limits, account_id="a-1"):
    return [LimitSet(account_id=account_id, limit=limit) for limit in limits]


def _snapshots(test_domain, identifier, aggregate_cls=Account):
    return test_domain.event_store._adapter.get_stream_messages(
        f"{aggregate_cls.meta_.stream_category}:snapshot-{identifier}"
    )


def _discards(caplog):
    return [r for r in caplog.records if r.getMessage() == "snapshot_discarded"]


@pytest.fixture
def snapshotted(test_domain):
    """Store one account with a creation event and a snapshot of it."""
    _write(test_domain, Opened(account_id="a-1", owner="Ann"))
    test_domain.create_snapshot(Account, "a-1")
    assert len(_snapshots(test_domain, "a-1")) == 1
    calls.clear()


@pytest.mark.usefixtures("snapshotted")
class TestLoadFromASnapshot:
    def test_later_events_get_one_final_check(self, test_domain):
        _write(test_domain, *_limits(6, 7), start=1)

        account = test_domain.event_store.load_aggregate(Account, "a-1")

        assert (account.limit, account.retries, account._version) == (7, 3, 2)
        # One check of the snapshot, and one after the last event.
        assert calls == ["post", "post"]

    def test_no_later_event_adds_no_check(self, test_domain):
        account = test_domain.event_store.load_aggregate(Account, "a-1")

        assert (account.owner, account.limit, account._version) == ("Ann", 10, 0)
        assert calls == ["post"]

    @pytest.mark.parametrize("at_version", [None, 2])
    def test_a_state_that_a_later_event_repairs_is_accepted(
        self, test_domain, at_version
    ):
        _write(test_domain, *_limits(1, 8), start=1)

        account = test_domain.event_store.load_aggregate(
            Account, "a-1", at_version=at_version
        )

        assert (account.limit, account._version) == (8, 2)

    def test_a_version_with_no_later_event_is_accepted(self, test_domain):
        _write(test_domain, *_limits(1), start=1)

        account = test_domain.event_store.load_aggregate(Account, "a-1", at_version=0)

        assert (account.limit, account._version) == (10, 0)

    @pytest.mark.parametrize("at_version", [None, 2])
    def test_a_final_state_that_breaks_an_invariant_raises(
        self, test_domain, at_version, caplog
    ):
        test_domain.config["snapshot_threshold"] = 2
        _write(test_domain, *_limits(8, 1), start=1)

        with (
            caplog.at_level(logging.WARNING, logger="protean.snapshot"),
            pytest.raises(ValidationError) as exc,
        ):
            test_domain.event_store.load_aggregate(
                Account, "a-1", at_version=at_version
            )

        assert exc.value.messages == {"limit": ["is below 5"]}
        assert _discards(caplog) == []
        assert len(_snapshots(test_domain, "a-1")) == 1

    def test_the_checks_are_on_after_the_load(self, test_domain):
        _write(test_domain, *_limits(6), start=1)
        account = test_domain.repository_for(Account).get("a-1")
        calls.clear()
        account.raise_(LimitSet(account_id="a-1", limit=7))
        assert calls == ["pre", "post"]

        with pytest.raises(ValidationError) as exc:
            account.raise_(LimitSet(account_id="a-1", limit=1))
        assert exc.value.messages == {"limit": ["is below 5"]}


class TestAStreamThatLeavesARequiredFieldUnset:
    @pytest.fixture(autouse=True)
    def incomplete_stream(self, test_domain):
        _write(test_domain, Opened(account_id="a-1"), *_limits(6, 7))

    def test_a_repository_get_raises_and_writes_no_snapshot(self, test_domain):
        test_domain.config["snapshot_threshold"] = 3

        with pytest.raises(ValidationError) as exc:
            test_domain.repository_for(Account).get("a-1")

        assert exc.value.messages == {"owner": [AFTER_REPLAY]}
        assert _snapshots(test_domain, "a-1") == []

    def test_create_snapshot_raises_and_writes_no_snapshot(self, test_domain):
        with pytest.raises(ValidationError) as exc:
            test_domain.create_snapshot(Account, "a-1")

        assert exc.value.messages == {"owner": [AFTER_REPLAY]}
        assert _snapshots(test_domain, "a-1") == []

    def test_an_as_of_load_raises(self, test_domain):
        with pytest.raises(ValidationError) as exc:
            test_domain.repository_for(Account).get("a-1", as_of=datetime.now(UTC))

        assert exc.value.messages == {"owner": [AFTER_REPLAY]}

    @pytest.mark.parametrize("run", ["one aggregate", "all aggregates"])
    def test_a_bulk_run_skips_it_with_one_warning(self, test_domain, caplog, run):
        _write(test_domain, Opened(account_id="a-2", owner="Bo"))

        with caplog.at_level(logging.WARNING):
            if run == "one aggregate":
                count = test_domain.create_snapshots(Account)
            else:
                count = test_domain.create_all_snapshots()["Account"]

        assert count == 1
        assert _snapshots(test_domain, "a-1") == []
        assert len(_snapshots(test_domain, "a-2")) == 1
        [record] = [
            r
            for r in caplog.records
            if r.getMessage().startswith("Snapshot not rebuilt")
        ]
        assert record.levelno == logging.WARNING
        assert "`Account` object with identifier a-1" in record.getMessage()
        assert AFTER_REPLAY in record.getMessage()
        assert record.exc_info is None

    def test_a_bulk_run_skips_an_aggregate_whose_invariant_raises_another_error(
        self, test_domain, caplog, monkeypatch
    ):
        _write(test_domain, Opened(account_id="a-2", owner="Bo"))
        _write(test_domain, Opened(account_id="a-3", owner="Cy"))
        check = Account._check_replayed_state

        def fail_for_bo(account):
            if account.owner == "Bo":
                raise TypeError("cannot compare None")
            check(account)

        monkeypatch.setattr(Account, "_check_replayed_state", fail_for_bo)

        with caplog.at_level(logging.WARNING):
            count = test_domain.create_snapshots(Account)

        assert count == 1
        assert _snapshots(test_domain, "a-2") == []
        assert len(_snapshots(test_domain, "a-3")) == 1
        [record] = [r for r in caplog.records if "identifier a-2" in r.getMessage()]
        assert "TypeError: cannot compare None" in record.getMessage()
        assert record.exc_info is not None

    def test_an_error_of_an_apply_handler_ends_a_bulk_run(
        self, test_domain, monkeypatch
    ):
        def fail(account, event):
            raise RuntimeError("handler failed")

        key = next(k for k in Account._projections if k.endswith("Opened"))
        monkeypatch.setitem(Account._projections, key, {fail})

        with pytest.raises(RuntimeError, match="handler failed"):
            test_domain.create_snapshots(Account)


def test_a_default_that_no_event_sets_keeps_the_snapshot_usable(test_domain, caplog):
    """A load past the threshold reuses the snapshot it wrote. Regression test for #2310."""
    test_domain.config["snapshot_threshold"] = 3
    repo = test_domain.repository_for(Account)
    account = Account._create_new(id="a-1")
    account.raise_(Opened(account_id="a-1", owner="Ann"))
    repo.add(account)

    retries = []
    with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
        for limit in range(11, 16):
            loaded = repo.get("a-1")
            retries.append(loaded.retries)
            loaded.raise_(LimitSet(account_id="a-1", limit=limit))
            repo.add(loaded)

    assert retries == [3, 3, 3, 3, 3]
    assert _discards(caplog) == []
    assert len(_snapshots(test_domain, "a-1")) == 1
    assert repo.get("a-1").limit == 15


factory_calls: list[str] = []


def _next_number() -> int:
    factory_calls.append("number")
    return len(factory_calls)


class Issued(Event, part_of="Invoice"):
    invoice_id = Identifier(required=True)
    number: int


class InvoiceLine(Entity, part_of="Invoice"):
    number: int = field(default_factory=_next_number)


class Invoice(Aggregate, event_sourced=True):
    number: int = field(default_factory=_next_number)
    lines = HasMany(InvoiceLine)

    @apply
    def issued(self, event: Issued) -> None:
        self.id = event.invoice_id
        self.number = event.number
        self.add_lines(InvoiceLine(id="l-1", number=event.number))


@pytest.mark.parametrize("absent_from", ["aggregate", "child"])
def test_a_snapshot_without_a_factory_field_is_discarded(
    test_domain, caplog, absent_from
):
    """The factory would give another value on each load, and the events hold the real one."""
    for element in (Invoice, InvoiceLine, Issued):
        test_domain.register(element)
    test_domain.init(traverse=False)
    invoice = Invoice._create_new(id="i-1")
    invoice.raise_(Issued(invoice_id="i-1", number=77))
    test_domain.repository_for(Invoice).add(invoice)
    test_domain.create_snapshot(Invoice, "i-1")
    data = dict(_snapshots(test_domain, "i-1", Invoice)[0]["data"])
    if absent_from == "aggregate":
        del data["number"]
    else:
        data["lines"] = [
            {k: v for k, v in line.items() if k != "number"} for line in data["lines"]
        ]
    test_domain.event_store._adapter.write_message(
        f"{Invoice.meta_.stream_category}:snapshot-i-1", "SNAPSHOT", data
    )
    factory_calls.clear()

    with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
        loaded = test_domain.repository_for(Invoice).get("i-1")

    assert (loaded.number, [line.number for line in loaded.lines]) == (77, [77])
    assert factory_calls == []
    [discard] = _discards(caplog)
    path = "number" if absent_from == "aggregate" else "lines.number"
    assert f"'{path}': ['has no value in the snapshot']" in discard.reason


class TeamJoined(Event, part_of="Player"):
    player_id = Identifier(required=True)
    team_id = Identifier(required=True)
    coach_id = Identifier()
    has_agent: bool = False


class Nicknamed(Event, part_of="Player"):
    player_id = Identifier(required=True)
    nickname = String(required=True)


class Team(Aggregate):
    name = String()


class Coach(Aggregate):
    name = String()


class Loan(Entity, part_of="Player"):
    team = Reference(Team, required=True)


class Agent(Entity, part_of="Player"):
    team = Reference(Team, required=True)


class Player(Aggregate, event_sourced=True):
    nickname = String(default="none")
    team = Reference(Team, required=True)
    coach = Reference(Coach)
    loans = HasMany(Loan)
    agent: Agent | None = None

    @apply
    def joined(self, event: TeamJoined) -> None:
        self.id = event.player_id
        self.team_id = event.team_id
        self.coach_id = event.coach_id
        self.add_loans(Loan(team_id=event.team_id))
        if event.has_agent:
            self.agent = Agent(team_id=UUID(AGENT_TEAM))

    @apply
    def nicknamed(self, event: Nicknamed) -> None:
        self.nickname = event.nickname


AGENT_TEAM = "6f1c1a52-7c57-4b6e-9d5e-1b1d3f0c2a11"


class TestLinksInASnapshot:
    @pytest.fixture(autouse=True)
    def player(self, test_domain):
        for element in (Team, Coach, Player, Loan, Agent, TeamJoined, Nicknamed):
            test_domain.register(element)
        test_domain.init(traverse=False)
        player = Player._create_new(id="p-1")
        player.raise_(TeamJoined(player_id="p-1", team_id="t-1", coach_id="c-1"))
        test_domain.repository_for(Player).add(player)

    @staticmethod
    def _links(player):
        return player.team_id, player.coach_id, [loan.team_id for loan in player.loans]

    @pytest.mark.parametrize("written_by", ["create_snapshot", "threshold"])
    def test_a_snapshot_restores_the_links(self, test_domain, caplog, written_by):
        repo = test_domain.repository_for(Player)
        if written_by == "create_snapshot":
            test_domain.create_snapshot(Player, "p-1")
        else:
            test_domain.config["snapshot_threshold"] = 1
            repo.get("p-1")
        [snapshot] = _snapshots(test_domain, "p-1", Player)
        assert (snapshot["data"]["team_id"], snapshot["data"]["coach_id"]) == (
            "t-1",
            "c-1",
        )

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            loaded = repo.get("p-1")

        assert self._links(loaded) == ("t-1", "c-1", ["t-1"])
        assert _discards(caplog) == []

    def test_a_snapshot_holds_the_link_of_a_single_child_as_text(self, test_domain):
        player = Player._create_new(id="p-2")
        player.raise_(TeamJoined(player_id="p-2", team_id="t-1", has_agent=True))
        repo = test_domain.repository_for(Player)
        repo.add(player)
        assert repo.get("p-2").agent.team_id == UUID(AGENT_TEAM)

        test_domain.create_snapshot(Player, "p-2")

        [snapshot] = _snapshots(test_domain, "p-2", Player)
        assert snapshot["data"]["agent"]["team_id"] == AGENT_TEAM
        assert repo.get("p-2").agent.team_id == AGENT_TEAM

    def test_a_snapshot_leaves_out_the_optional_link_to_the_parent(self, test_domain):
        test_domain.create_snapshot(Player, "p-1")

        [snapshot] = _snapshots(test_domain, "p-1", Player)
        [loan] = snapshot["data"]["loans"]
        assert loan["team_id"] == "t-1"
        assert "player_id" not in loan
        [loaded] = test_domain.repository_for(Player).get("p-1").loans
        assert loaded.player_id == "p-1"

    def test_a_snapshot_without_a_required_link_is_discarded(self, test_domain, caplog):
        test_domain.create_snapshot(Player, "p-1")
        [snapshot] = _snapshots(test_domain, "p-1", Player)
        data = {k: v for k, v in snapshot["data"].items() if k != "team_id"}
        test_domain.event_store._adapter.write_message(
            f"{Player.meta_.stream_category}:snapshot-p-1", "SNAPSHOT", data
        )

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            loaded = test_domain.repository_for(Player).get("p-1")

        assert len(_discards(caplog)) == 1
        assert self._links(loaded) == ("t-1", "c-1", ["t-1"])

    def test_a_snapshot_without_an_optional_link_loads(self, test_domain, caplog):
        test_domain.create_snapshot(Player, "p-1")
        [snapshot] = _snapshots(test_domain, "p-1", Player)
        data = {k: v for k, v in snapshot["data"].items() if k != "coach_id"}
        test_domain.event_store._adapter.write_message(
            f"{Player.meta_.stream_category}:snapshot-p-1", "SNAPSHOT", data
        )

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            loaded = test_domain.repository_for(Player).get("p-1")

        assert _discards(caplog) == []
        assert self._links(loaded) == ("t-1", None, ["t-1"])
