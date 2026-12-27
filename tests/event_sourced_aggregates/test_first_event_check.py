"""``raise_()`` refuses a first event whose state a load would refuse."""

from enum import Enum

import pytest

from protean import Aggregate, Entity, Event, ValueObject, invariant
from protean.core.aggregate import apply, atomic_change
from protean.exceptions import InvalidOperationError, ValidationError
from protean.fields import (
    HasMany,
    HasOne,
    Identifier,
    Integer,
    Reference,
    Status,
    String,
    ValueObjectList,
)
from protean.fields import ValueObject as ValueObjectField
from protean.utils.reflection import declared_fields

AFTER_FIRST = (
    "holds `None` after the first event, and the field does not accept `None`. "
    "The creation event must carry it, and its `@apply` method must set it"
)

handled: list[str] = []


@pytest.fixture(autouse=True)
def clear_handled():
    handled.clear()


class Opened(Event, part_of="Account"):
    account_id = Identifier(required=True)
    owner = String()
    sets_id: bool = True


class Closed(Event, part_of="Account"):
    account_id = Identifier(required=True)


class Welcomed(Event, part_of="Account"):
    account_id = Identifier(required=True)


class OpenedWithWelcome(Event, part_of="Account"):
    account_id = Identifier(required=True)
    owner = String()


class OpenedAndFailed(Event, part_of="Account"):
    account_id = Identifier(required=True)


class Contact(Entity, part_of="Account"):
    name: str


class Account(Aggregate, event_sourced=True, fact_events=True):
    owner = String(required=True)
    status: str = "NEW"
    contacts = HasMany(Contact)

    @invariant.post
    def owner_is_not_blocked(self):
        if self.owner.lower() == "blocked":
            raise ValidationError({"owner": ["is blocked"]})

    @apply
    def opened(self, event: Opened) -> None:
        handled.append("opened")
        self.status = "OPEN"
        if event.sets_id:
            self.id = event.account_id
        if event.owner:
            self.owner = event.owner

    @apply
    def closed(self, event: Closed) -> None:
        handled.append("closed")
        self.status = "CLOSED"

    @apply
    def welcomed(self, event: Welcomed) -> None:
        handled.append("welcomed")

    @apply
    def opened_with_welcome(self, event: OpenedWithWelcome) -> None:
        self.owner = event.owner
        self.raise_(Welcomed(account_id=event.account_id))
        self.id = event.account_id

    @apply
    def opened_and_failed(self, event: OpenedAndFailed) -> None:
        handled.append("opened_and_failed")
        self.status = "OPEN"
        self.owner = "blocked"
        raise RuntimeError("handler failed")


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Account,
        Contact,
        Opened,
        Closed,
        Welcomed,
        OpenedWithWelcome,
        OpenedAndFailed,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)


def _assert_untouched(account, *, owner):
    assert account._events == []
    assert (account._version, account._event_position) == (-1, -1)
    assert (account.owner, account.status) == (owner, "NEW")
    assert account._disable_invariant_checks is False
    assert account._atomic_snapshots == []


class TestAggregateFromCreateNew:
    def test_a_required_field_left_unset_is_refused_and_undone(self):
        account = Account._create_new(id="a-1")

        with pytest.raises(ValidationError) as exc:
            account.raise_(Opened(account_id="a-1"))

        assert exc.value.messages == {"owner": [AFTER_FIRST]}
        _assert_untouched(account, owner=None)
        assert account.id == "a-1"

    def test_a_corrected_event_passes_after_a_refusal(self):
        account = Account._create_new(id="a-1")
        with pytest.raises(ValidationError):
            account.raise_(Opened(account_id="a-1"))

        account.raise_(Opened(account_id="a-1", owner="Ann"))

        assert (account.owner, account.status, account._version) == ("Ann", "OPEN", 0)
        assert len(account._events) == 1

    def test_a_second_incomplete_event_is_refused_again(self):
        account = Account._create_new(id="a-1")
        for _ in range(2):
            with pytest.raises(ValidationError) as exc:
                account.raise_(Opened(account_id="a-1"))
            assert exc.value.messages == {"owner": [AFTER_FIRST]}

    def test_an_identity_that_the_handler_does_not_set_is_refused(self):
        account = Account._create_new(id="a-1")

        with pytest.raises(ValidationError) as exc:
            account.raise_(Opened(account_id="a-1", owner="Ann", sets_id=False))

        assert exc.value.messages == {"id": [AFTER_FIRST]}
        _assert_untouched(account, owner=None)

    def test_a_complete_event_runs_the_handler_once(self):
        account = Account._create_new(id="a-1")

        account.raise_(Opened(account_id="a-1", owner="Ann"))

        assert handled == ["opened"]
        assert Account.from_events(account._events).to_dict() == account.to_dict()

    def test_a_failing_post_invariant_still_raises(self):
        account = Account._create_new(id="a-1")

        with pytest.raises(ValidationError) as exc:
            account.raise_(Opened(account_id="a-1", owner="Blocked"))

        assert exc.value.messages == {"owner": ["is blocked"]}
        _assert_untouched(account, owner=None)

    def test_a_value_outside_the_event_does_not_hide_the_unset_field(self):
        """A value set between ``_create_new()`` and ``raise_()`` is lost at the next load."""
        account = Account._create_new(id="a-1")
        account.__dict__["owner"] = "Ann"

        with pytest.raises(ValidationError) as exc:
            account.raise_(Opened(account_id="a-1"))

        assert exc.value.messages == {"owner": [AFTER_FIRST]}
        _assert_untouched(account, owner="Ann")


class SlugMade(Event, part_of="Ticket"):
    ticket_id = Identifier(required=True)
    fails: bool = False


class SlugNoted(Event, part_of="Ticket"):
    slug = String()


class IdAssignedAndFailed(Event, part_of="Ticket"):
    ticket_id = Identifier(required=True)


class Ticket(Aggregate, event_sourced=True):
    slug = String()
    seen = String()

    @apply
    def renamed(self, event: IdAssignedAndFailed) -> None:
        self.id = event.ticket_id
        raise RuntimeError("handler failed")

    @apply
    def made(self, event: SlugMade) -> None:
        self.slug = f"ord-{self.id}"
        self.raise_(SlugNoted(slug=self.slug))
        if event.fails:
            raise RuntimeError("handler failed")
        if self.id is None:
            self.id = event.ticket_id

    @apply
    def noted(self, event: SlugNoted) -> None:
        self.seen = event.slug


class TestIdentifierInTheCreationHandler:
    @pytest.fixture(autouse=True)
    def register_ticket(self, test_domain):
        for element in (Ticket, SlugMade, SlugNoted, IdAssignedAndFailed):
            test_domain.register(element)
        test_domain.init(traverse=False)

    @pytest.mark.parametrize("built_by", ["create_new", "constructor"])
    def test_it_reads_as_none_until_the_handler_assigns_it(self, built_by):
        """The live handler sees what a load sees, so both give the same state."""
        ticket = (
            Ticket._create_new(id="1") if built_by == "create_new" else Ticket(id="1")
        )

        ticket.raise_(SlugMade(ticket_id="1"))

        assert (ticket.id, ticket.slug) == ("1", "ord-None")
        assert Ticket.from_events(ticket._events[:1]).slug == ticket.slug

    def test_an_event_raised_before_the_assignment_keeps_the_stream(self):
        ticket = Ticket._create_new(id="1")

        ticket.raise_(SlugMade(ticket_id="1"))

        streams = [event._metadata.headers.stream for event in ticket._events]
        assert len(streams) == 2
        assert set(streams) == {f"{Ticket.meta_.stream_category}-1"}

    @pytest.mark.parametrize("built_by", ["create_new", "constructor"])
    def test_another_identifier_is_refused_and_undone(self, built_by):
        ticket = (
            Ticket._create_new(id="1") if built_by == "create_new" else Ticket(id="1")
        )

        with pytest.raises(InvalidOperationError, match="cannot be changed"):
            ticket.raise_(SlugMade(ticket_id="2"))

        assert (ticket.id, ticket.slug) == ("1", None)
        assert (ticket._events, ticket._version) == ([], -1)

    def test_an_error_in_the_handler_leaves_the_identifier(self):
        ticket = Ticket._create_new(id="1")

        with pytest.raises(RuntimeError, match="handler failed"):
            ticket.raise_(SlugMade(ticket_id="1", fails=True))

        assert ticket.id == "1"
        assert ticket._events == []

    def test_an_error_after_another_identifier_restores_the_held_one(self):
        ticket = Ticket._create_new(id="1")

        with pytest.raises(RuntimeError, match="handler failed"):
            ticket.raise_(IdAssignedAndFailed(ticket_id="2"))

        assert ticket.id == "1"
        ticket.raise_(SlugMade(ticket_id="1"))
        assert len(ticket._events) == 2

    @pytest.mark.parametrize("built_by", ["create_new", "constructor"])
    def test_an_enricher_reads_the_identifier_before_the_assignment(
        self, test_domain, built_by
    ):
        test_domain.register_event_enricher(
            lambda event, ticket: {"ticket": ticket.id.upper()}
        )
        ticket = (
            Ticket._create_new(id="t") if built_by == "create_new" else Ticket(id="t")
        )

        ticket.raise_(SlugMade(ticket_id="t"))

        extensions = [event._metadata.extensions for event in ticket._events]
        assert extensions == [{"ticket": "T"}, {"ticket": "T"}]
        assert ticket.slug == "ord-None"


class SettingsMade(Event, part_of="Settings"):
    settings_id = Identifier(required=True)
    sets_id: bool = True


class Settings(Aggregate, event_sourced=True):
    settings_id = Identifier(identifier=True, default="global")
    seen_id = String()

    @apply
    def made(self, event: SettingsMade) -> None:
        self.seen_id = f"saw {self.settings_id}"
        if event.sets_id:
            self.settings_id = event.settings_id


@pytest.mark.parametrize("built_by", ["create_new", "constructor"])
class TestIdentifierWithAConstantDefault:
    @pytest.fixture(autouse=True)
    def register_settings(self, test_domain):
        for element in (Settings, SettingsMade):
            test_domain.register(element)
        test_domain.init(traverse=False)

    @staticmethod
    def _build(built_by, settings_id):
        if built_by == "create_new":
            return Settings._create_new(settings_id=settings_id)
        return Settings(settings_id=settings_id)

    @pytest.mark.parametrize("settings_id", ["global", "team-1"])
    def test_a_replay_gives_the_live_state(self, built_by, settings_id):
        settings = self._build(built_by, settings_id)

        settings.raise_(SettingsMade(settings_id=settings_id))
        rebuilt = Settings.from_events(settings._events)

        assert (settings.settings_id, settings.seen_id) == (settings_id, "saw None")
        assert rebuilt.to_dict() == settings.to_dict()

    def test_the_default_does_not_stand_in_for_the_event(self, built_by):
        settings = self._build(built_by, "global")

        with pytest.raises(ValidationError) as exc:
            settings.raise_(SettingsMade(settings_id="global", sets_id=False))

        assert exc.value.messages == {"settings_id": [AFTER_FIRST]}
        assert settings.settings_id == "global"


class Address(ValueObject):
    city: str


class Carrier(Aggregate):
    name = String()


class Label(Entity, part_of="Parcel"):
    text: str


class ParcelBooked(Event, part_of="Parcel"):
    parcel_id = Identifier(required=True)
    leaves_out = String()


class Parcel(Aggregate, event_sourced=True):
    carrier = Reference(Carrier, required=True)
    label: Label
    stops = ValueObjectList(content_type=ValueObjectField(Address), required=True)

    @apply
    def booked(self, event: ParcelBooked) -> None:
        self.id = event.parcel_id
        if event.leaves_out != "carrier":
            self.carrier_id = "c-1"
        if event.leaves_out != "label":
            self.label = Label(text="L")
        if event.leaves_out != "stops":
            self.stops = [Address(city="Pune")]


class TestValuesThatOnlyTheConstructorSet:
    @pytest.fixture(autouse=True)
    def register_parcel(self, test_domain):
        for element in (Address, Carrier, Parcel, Label, ParcelBooked):
            test_domain.register(element)
        test_domain.init(traverse=False)

    @pytest.mark.parametrize("built_by", ["create_new", "constructor"])
    @pytest.mark.parametrize("name", ["carrier", "label", "stops"])
    def test_a_field_the_event_leaves_out_is_refused(self, built_by, name):
        parcel = (
            Parcel._create_new(id="p-1")
            if built_by == "create_new"
            else Parcel(
                id="p-1",
                carrier_id="c-1",
                label=Label(text="L"),
                stops=[Address(city="Pune")],
            )
        )

        with pytest.raises(ValidationError) as exc:
            parcel.raise_(ParcelBooked(parcel_id="p-1", leaves_out=name))

        assert exc.value.messages == {name: [AFTER_FIRST]}

    def test_a_link_set_outside_the_event_does_not_hide_the_unset_link(self):
        parcel = Parcel._create_new(id="p-1")
        parcel.__dict__["carrier_id"] = "c-1"

        with pytest.raises(ValidationError) as exc:
            parcel.raise_(ParcelBooked(parcel_id="p-1", leaves_out="carrier"))

        assert exc.value.messages == {"carrier": [AFTER_FIRST]}

    def test_a_child_set_outside_the_event_does_not_hide_the_unset_child(self):
        parcel = Parcel._create_new(id="p-1")
        declared_fields(Parcel)["label"].set_cached_value(parcel, Label(text="L"))

        with pytest.raises(ValidationError) as exc:
            parcel.raise_(ParcelBooked(parcel_id="p-1", leaves_out="label"))

        assert exc.value.messages == {"label": [AFTER_FIRST]}

    def test_an_identifier_given_to_the_constructor_does_not_hide_an_unset_one(
        self, test_domain
    ):
        class NoteAdded(Event, part_of="Note"):
            text = String()

        class Note(Aggregate, event_sourced=True):
            text = String()

            @apply
            def added(self, event: NoteAdded) -> None:
                handled.append("added")
                self.text = event.text

        test_domain.register(Note)
        test_domain.register(NoteAdded)
        test_domain.init(traverse=False)
        note = Note(id="n-1")

        with pytest.raises(ValidationError) as exc:
            note.raise_(NoteAdded(text="Hi"))

        assert exc.value.messages == {"id": [AFTER_FIRST]}
        assert handled == ["added"]
        assert (note.id, note.text) == ("n-1", None)

    def test_an_identifier_given_to_the_constructor_runs_the_handler_twice(
        self, test_domain
    ):
        class NoteAdded(Event, part_of="Note"):
            note_id = Identifier(required=True)

        class Note(Aggregate, event_sourced=True):
            @apply
            def added(self, event: NoteAdded) -> None:
                handled.append("added")
                self.id = event.note_id

        test_domain.register(Note)
        test_domain.register(NoteAdded)
        test_domain.init(traverse=False)

        Note(id="n-1").raise_(NoteAdded(note_id="n-1"))
        assert handled == ["added", "added"]

        handled.clear()
        Note._create_new(id="n-1").raise_(NoteAdded(note_id="n-1"))
        assert handled == ["added"]

    def test_a_default_that_does_not_equal_itself_runs_the_handler_twice(
        self, test_domain
    ):
        class ProbeAdded(Event, part_of="Probe"):
            probe_id = Identifier(required=True)

        class Probe(Aggregate, event_sourced=True):
            reading: float = float("nan")

            @apply
            def added(self, event: ProbeAdded) -> None:
                handled.append("added")
                self.id = event.probe_id

        test_domain.register(Probe)
        test_domain.register(ProbeAdded)
        test_domain.init(traverse=False)

        Probe._create_new(id="p-1").raise_(ProbeAdded(probe_id="p-1"))

        assert handled == ["added", "added"]


class TestAggregateFromTheConstructor:
    def test_a_required_field_left_unset_is_refused(self):
        account = Account(id="a-1", owner="Ann")

        with pytest.raises(ValidationError) as exc:
            account.raise_(Opened(account_id="a-1"))

        assert exc.value.messages == {"owner": [AFTER_FIRST]}
        _assert_untouched(account, owner="Ann")

    def test_one_error_names_every_unset_field(self):
        account = Account(id="a-1", owner="Ann")

        with pytest.raises(ValidationError) as exc:
            account.raise_(Opened(account_id="a-1", sets_id=False))

        assert exc.value.messages == {"id": [AFTER_FIRST], "owner": [AFTER_FIRST]}

    def test_a_complete_event_runs_the_handler_twice(self):
        account = Account(id="a-1", owner="Ann")

        account.raise_(Opened(account_id="a-1", owner="Ann"))

        assert handled == ["opened", "opened"]
        assert (account.status, account._version) == ("OPEN", 0)
        assert len(account._events) == 1

    def test_an_error_the_handler_raises_leaves_the_fields_unchanged(self):
        account = Account(id="a-1", owner="Ann")

        with pytest.raises(RuntimeError, match="handler failed"):
            account.raise_(OpenedAndFailed(account_id="a-1"))

        assert handled == ["opened_and_failed"]
        _assert_untouched(account, owner="Ann")

    def test_children_given_to_the_constructor_stay(self):
        account = Account(id="a-1", owner="Ann", contacts=[Contact(name="Bo")])

        account.raise_(Opened(account_id="a-1", owner="Ann"))

        assert [contact.name for contact in account.contacts] == ["Bo"]


class GiftOrdered(Event, part_of="Gift"):
    gift_id = Identifier(required=True)
    note: str | None = None
    size: int | None = None


class NoteWritten(Event, part_of="Gift"):
    note: str


class Gift(Aggregate, event_sourced=True):
    note: str | None = None
    size = Integer(default=0, min_value=1)

    @invariant.post
    def note_is_needed(self):
        handled.append("invariant")
        if self.note is None:
            raise ValidationError({"note": ["is needed"]})
        if self.note == "crash":
            raise RuntimeError("invariant failed")
        if self.note == "interrupt":
            raise KeyboardInterrupt

    @apply
    def ordered(self, event: GiftOrdered) -> None:
        self.id = event.gift_id
        if event.note is not None:
            self.note = event.note
        if event.size is not None:
            self.size = event.size

    @apply
    def written(self, event: NoteWritten) -> None:
        self.note = event.note


def _gift(built_by):
    if built_by == "create_new":
        return Gift._create_new(id="g-1")
    return Gift(id="g-1", note="gift", size=2)


def _stored_events(domain):
    return domain.event_store.read(f"{Gift.meta_.stream_category}-g-1")


@pytest.mark.parametrize("built_by", ["create_new", "constructor"])
class TestStateThatALoadRefuses:
    @pytest.fixture(autouse=True)
    def register_gift(self, test_domain):
        for element in (Gift, GiftOrdered, NoteWritten):
            test_domain.register(element)
        test_domain.init(traverse=False)

    @pytest.mark.parametrize(
        ("carried", "refused"),
        [({"size": 2}, "note"), ({"note": "gift"}, "size")],
        ids=["post_invariant", "default_that_fails_its_field_check"],
    )
    def test_the_event_is_refused_and_not_stored(
        self, test_domain, built_by, carried, refused
    ):
        gift = _gift(built_by)
        before = (gift.id, gift.note, gift.size)

        with pytest.raises(ValidationError) as exc:
            gift.raise_(GiftOrdered(gift_id="g-1", **carried))

        assert set(exc.value.messages) == {refused}
        assert (gift.id, gift.note, gift.size) == before
        assert (gift._events, gift._version, gift._event_position) == ([], -1, -1)
        assert gift._disable_invariant_checks is False
        assert gift._atomic_snapshots == []
        test_domain.repository_for(Gift).add(gift)
        assert _stored_events(test_domain) == []

    def test_a_corrected_event_is_stored_and_loads(self, test_domain, built_by):
        gift = _gift(built_by)
        with pytest.raises(ValidationError):
            gift.raise_(GiftOrdered(gift_id="g-1", size=2))

        gift.raise_(GiftOrdered(gift_id="g-1", note="gift", size=2))

        repo = test_domain.repository_for(Gift)
        repo.add(gift)
        assert len(_stored_events(test_domain)) == 1
        assert repo.get("g-1").to_dict() == gift.to_dict()

    @pytest.mark.parametrize(
        ("note", "error"), [("crash", RuntimeError), ("interrupt", KeyboardInterrupt)]
    )
    def test_an_error_from_an_invariant_undoes_the_event(self, built_by, note, error):
        gift = _gift(built_by)
        before = (gift.id, gift.note, gift.size)

        with pytest.raises(error):
            gift.raise_(GiftOrdered(gift_id="g-1", note=note, size=2))

        assert (gift.id, gift.note, gift.size) == before
        assert (gift._events, gift._version) == ([], -1)
        assert gift._atomic_snapshots == []

    def test_a_refusal_inside_a_change_leaves_the_checks_of_the_change_off(
        self, built_by
    ):
        gift = _gift(built_by)

        with atomic_change(gift):
            with pytest.raises(ValidationError):
                gift.raise_(GiftOrdered(gift_id="g-1", size=2))
            assert gift._disable_invariant_checks is True
            gift.raise_(GiftOrdered(gift_id="g-1", note="gift", size=2))

        assert (gift.note, len(gift._events)) == ("gift", 1)
        assert gift._disable_invariant_checks is False

    def test_a_second_event_in_one_change_does_not_repair_the_first(self, built_by):
        gift = _gift(built_by)

        with pytest.raises(ValidationError) as exc:
            with atomic_change(gift):
                gift.raise_(GiftOrdered(gift_id="g-1", size=2))
                gift.raise_(NoteWritten(note="later"))

        assert exc.value.messages == {"note": ["is needed"]}
        assert gift._events == []

    def test_a_second_event_runs_no_check_of_a_load(self, built_by):
        gift = _gift(built_by)
        gift.raise_(GiftOrdered(gift_id="g-1", note="gift", size=2))
        handled.clear()

        gift.raise_(NoteWritten(note="later"))

        assert handled == ["invariant"]


class TestEventsThatAreNotChecked:
    def test_a_later_event_runs_its_handler_once(self):
        account = Account(id="a-1", owner="Ann")
        account.raise_(Opened(account_id="a-1", owner="Ann"))
        handled.clear()

        account.raise_(Closed(account_id="a-1"))

        assert handled == ["closed"]
        assert account.status == "CLOSED"

    def test_an_event_on_a_loaded_aggregate_runs_its_handler_once(self, test_domain):
        account = Account(id="a-1", owner="Ann")
        account.raise_(Opened(account_id="a-1", owner="Ann"))
        repo = test_domain.repository_for(Account)
        repo.add(account)
        loaded = repo.get("a-1")
        handled.clear()

        loaded.raise_(Closed(account_id="a-1"))

        assert handled == ["closed"]
        assert loaded.status == "CLOSED"

    def test_a_fact_event_on_an_aggregate_without_events_is_recorded(self):
        account = Account(id="a-1", owner="Ann")

        account.raise_(account._fact_event_cls(**account.to_dict()))

        assert len(account._events) == 1
        assert handled == []

    @pytest.mark.parametrize("built_by", ["create_new", "constructor"])
    def test_an_event_that_the_creation_handler_raises(self, built_by):
        """The nested event leaves the identifier unset, and the creation event sets it afterwards."""
        account = (
            Account._create_new(id="a-1")
            if built_by == "create_new"
            else Account(id="a-1", owner="Ann")
        )

        account.raise_(OpenedWithWelcome(account_id="a-1", owner="Ann"))

        assert [type(event) for event in account._events] == [
            OpenedWithWelcome,
            Welcomed,
        ]
        assert (account.id, account.owner) == ("a-1", "Ann")

    def test_a_creation_handler_that_raises_an_event_replays(self):
        replayed = Account.from_events(
            [OpenedWithWelcome(account_id="a-1", owner="Ann")]
        )

        assert (replayed.id, replayed.owner) == ("a-1", "Ann")

    def test_a_state_based_aggregate_is_not_checked(self, test_domain):
        class Posted(Event, part_of="Post"):
            post_id = Identifier(required=True)

        class Post(Aggregate):
            title = String(required=True)

        test_domain.register(Post)
        test_domain.register(Posted)
        test_domain.init(traverse=False)
        post = Post(title="Hello")

        post.raise_(Posted(post_id=post.id))

        assert len(post._events) == 1

    def test_an_event_that_another_aggregate_raises_during_a_replay(self, test_domain):
        """The creation handler of a trip raises an event on a log, whose handler raises one on the trip."""
        trips = []

        class TripStarted(Event, part_of="Trip"):
            trip_id = Identifier(required=True)

        class TripLogged(Event, part_of="Trip"):
            trip_id = Identifier(required=True)

        class LogOpened(Event, part_of="Log"):
            log_id = Identifier(required=True)

        class Log(Aggregate, event_sourced=True):
            @apply
            def opened(self, event: LogOpened) -> None:
                self.id = event.log_id
                trips[-1].raise_(TripLogged(trip_id="t-1"))

        class Trip(Aggregate, event_sourced=True):
            owner = String(required=True)
            logged: bool = False

            @apply
            def started(self, event: TripStarted) -> None:
                trips.append(self)
                Log._create_new(id="l-1").raise_(LogOpened(log_id="l-1"))
                self.id = event.trip_id
                self.owner = "Ann"

            @apply
            def log(self, event: TripLogged) -> None:
                self.logged = True

        for element in (Trip, Log, TripStarted, TripLogged, LogOpened):
            test_domain.register(element)
        test_domain.init(traverse=False)
        trip = Trip._create_new(id="t-1")
        trip.raise_(TripStarted(trip_id="t-1"))
        repo = test_domain.repository_for(Trip)
        repo.add(trip)

        loaded = repo.get("t-1")

        assert (loaded.id, loaded.owner, loaded.logged) == ("t-1", "Ann", True)


def test_an_aggregate_without_an_identifier_takes_its_first_event(test_domain):
    class Measured(Event, part_of="Reading"):
        level: int

    class Reading(Aggregate, event_sourced=True, auto_add_id_field=False):
        level: int = 0

        @apply
        def measured(self, event: Measured) -> None:
            self.level = event.level

    test_domain.register(Reading)
    test_domain.register(Measured)
    test_domain.init(traverse=False)
    reading = Reading(level=1)

    reading.raise_(Measured(level=2))

    assert (reading.level, len(reading._events)) == (2, 1)


def test_a_falsy_child_does_not_hide_a_child_that_the_event_leaves_out(test_domain):
    class BoxOpened(Event, part_of="Box"):
        box_id = Identifier(required=True)

    class Tray(Entity, part_of="Box"):
        name = String()

        def __len__(self):
            return 0

    class Box(Aggregate, event_sourced=True):
        tray = HasOne(Tray)

        @invariant.post
        def tray_is_needed(self):
            if self.tray is None:
                raise ValidationError({"tray": ["is needed"]})

        @apply
        def opened(self, event: BoxOpened) -> None:
            self.id = event.box_id

    for element in (Box, Tray, BoxOpened):
        test_domain.register(element)
    test_domain.init(traverse=False)
    # An identifier passed to the constructor would run the handler twice by itself.
    box = Box(tray=Tray(name="top"))

    with pytest.raises(ValidationError) as exc:
        box.raise_(BoxOpened(box_id=box.id))

    assert exc.value.messages == {"tray": ["is needed"]}


@pytest.mark.parametrize(("status", "accepted"), [("PAID", True), ("SENT", False)])
def test_a_creation_event_follows_the_transitions_from_the_default(
    test_domain, status, accepted
):
    class State(Enum):
        DRAFT = "DRAFT"
        PAID = "PAID"
        SENT = "SENT"

    class BillMade(Event, part_of="Bill"):
        bill_id = Identifier(required=True)
        status = String(required=True)

    class Bill(Aggregate, event_sourced=True):
        status = Status(
            State,
            default="DRAFT",
            transitions={State.DRAFT: [State.PAID], State.PAID: [State.SENT]},
        )

        @apply
        def made(self, event: BillMade) -> None:
            self.id = event.bill_id
            self.status = event.status

    test_domain.register(Bill)
    test_domain.register(BillMade)
    test_domain.init(traverse=False)
    bill = Bill._create_new(id="b-1")
    event = BillMade(bill_id="b-1", status=status)

    if accepted:
        bill.raise_(event)
        assert bill.status == "PAID"
    else:
        with pytest.raises(ValidationError) as exc:
            bill.raise_(event)
        assert set(exc.value.messages) == {"status"}
        assert (bill.status, bill._events) == ("DRAFT", [])


class LoanMade(Event, part_of="Loan"):
    loan_id = Identifier(required=True)


class LinkCleared(Event, part_of="Loan"):
    how = String(required=True)


class Guarantor(Entity, part_of="Loan"):
    bank = Reference(Carrier, required=True)


class Loan(Aggregate, event_sourced=True):
    bank = Reference(Carrier, required=True)
    broker = Reference(Carrier)
    guarantors = HasMany(Guarantor)

    @apply
    def made(self, event: LoanMade) -> None:
        self.id = event.loan_id
        self.bank_id = "b-1"
        self.broker_id = "b-2"
        self.add_guarantors(Guarantor(bank_id="b-1"))

    @apply
    def cleared(self, event: LinkCleared) -> None:
        if event.how == "assign":
            self.bank_id = None
        elif event.how == "delete":
            del self.bank_id
        elif event.how == "delete the reference":
            del self.bank
        elif event.how == "assign on a child":
            self.guarantors[0].bank_id = None
        elif event.how == "move":
            self.bank_id = "b-3"
            self.broker_id = None
            self.remove_guarantors(self.guarantors[0])


class TestClearingALink:
    @pytest.fixture
    def loan(self, test_domain):
        for element in (Carrier, Loan, Guarantor, LoanMade, LinkCleared):
            test_domain.register(element)
        test_domain.init(traverse=False)
        loan = Loan._create_new(id="l-1")
        loan.raise_(LoanMade(loan_id="l-1"))
        return loan

    @pytest.mark.parametrize(
        "how", ["assign", "delete", "delete the reference", "assign on a child"]
    )
    def test_a_later_event_cannot_clear_a_required_link(self, loan, how):
        with pytest.raises(ValidationError) as exc:
            loan.raise_(LinkCleared(how=how))

        assert exc.value.messages == {"bank": ["is required"]}
        assert (loan.bank_id, loan.guarantors[0].bank_id) == ("b-1", "b-1")
        assert len(loan._events) == 1

    def test_a_later_event_can_change_it_and_clear_an_optional_one(
        self, test_domain, loan
    ):
        loan.raise_(LinkCleared(how="move"))
        repo = test_domain.repository_for(Loan)
        repo.add(loan)

        loaded = repo.get("l-1")

        assert (loaded.bank_id, loaded.broker_id) == ("b-3", None)
        assert loaded.guarantors == []

    def test_a_stored_event_may_clear_a_link_that_a_later_one_sets(self, loan):
        loaded = Loan.from_events(
            [
                LoanMade(loan_id="l-1"),
                LinkCleared(how="assign"),
                LinkCleared(how="move"),
            ]
        )

        assert loaded.bank_id == "b-3"
