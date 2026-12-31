"""A rollback puts back the state each save in the Unit of Work changed on the saved objects (#2595)."""

from unittest.mock import PropertyMock, patch

import pytest

from protean import Aggregate, Entity, Event
from protean.adapters.database.memory import MemorySession
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import TransactionError
from protean.fields import FieldSpec, field
from protean.port.database import DatabaseCapabilities
from protean.utils.globals import current_domain

_MODULE = "tests.unit_of_work.test_rollback_entity_state"


class Order(Aggregate):
    name: str = "o"
    lines: list["Line"] = field(default_factory=list)
    note: "Note | None" = None


class Line(Entity, part_of=Order):
    name: str = "l"
    parts: list["Part"] = field(default_factory=list)


class Part(Entity, part_of=Line):
    name: str = "p"


class Note(Entity, part_of=Order):
    text: str = "n"


class Ticket(Aggregate, fact_events=True):
    title: str = "t"


class TicketTouched(Event, part_of=Ticket):
    title: str | None = None


class Cart(Aggregate):
    items: list["Item"] = field(default_factory=list)


class Item(Entity, part_of=Cart):
    number = FieldSpec(
        str, field_kind="auto", identifier=True, required=False, default=None
    )
    name: str = "i"


class Tally(Aggregate):
    name: str = "t"


class Counter(Aggregate, database="secondary"):
    name: str = "c"


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(Line)
    test_domain.register(Part)
    test_domain.register(Note)
    test_domain.register(Ticket)
    test_domain.register(TicketTouched)
    test_domain.register(Cart)
    test_domain.register(Item)
    test_domain.register(Tally)
    test_domain.init(traverse=False)


def _stored(cls):
    return current_domain.repository_for(cls)._dao.query.all().items


def _stored_names(cls):
    return {item.name for item in _stored(cls)}


def _add(order):
    current_domain.repository_for(order.__class__).add(order)


def _add_and_roll_back(order):
    with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
        _add(order)
        raise RuntimeError("abort")


def _stored_order():
    """Store an order with lines ``a`` (holding part ``x``) and ``b`` and note ``n1``, and load it."""
    order = Order(
        lines=[Line(name="a", parts=[Part(name="x")]), Line(name="b")],
        note=Note(text="n1"),
    )
    _add(order)
    return current_domain.repository_for(Order).get(order.id)


def _line(order, name):
    [line] = [line for line in order.lines if line.name == name]
    return line


def _flags(entity):
    state = entity.state_
    return state.is_new, state.is_changed, state.is_destroyed


def _remove_line_a(order):
    order.lines.remove(_line(order, "a"))


def _unset_note(order):
    order.note = None


def _replace_note(order):
    order.note = Note(text="n2")


def _remove_part_x(order):
    line_a = _line(order, "a")
    line_a.parts.remove(line_a.parts[0])


def _assert_line_a_removed():
    assert _stored_names(Line) == {"b"}
    assert _stored(Part) == []


def _assert_note_removed():
    assert _stored(Note) == []


def _assert_note_replaced():
    assert {note.text for note in _stored(Note)} == {"n2"}


def _assert_part_x_removed():
    assert _stored(Part) == []
    assert _stored_names(Line) == {"a", "b"}


class TestRetryAfterRollback:
    def test_removed_line_and_its_part_are_deleted(self):
        order = _stored_order()
        _remove_line_a(order)

        _add_and_roll_back(order)
        _add(order)

        _assert_line_a_removed()

    def test_unset_note_is_deleted(self):
        order = _stored_order()
        _unset_note(order)

        _add_and_roll_back(order)
        _add(order)

        _assert_note_removed()

    def test_replaced_note_is_swapped(self):
        order = _stored_order()
        _replace_note(order)

        _add_and_roll_back(order)
        _add(order)

        _assert_note_replaced()

    def test_removed_part_is_deleted_and_lines_stay(self):
        order = _stored_order()
        _remove_part_x(order)

        _add_and_roll_back(order)
        _add(order)

        _assert_part_x_removed()

    def test_new_order_is_new_again_and_stored_on_retry(self):
        order = Order(name="fresh", lines=[Line(name="a"), Line(name="b")])

        _add_and_roll_back(order)

        assert order.state_.is_new
        assert len(order.lines) == 2
        assert all(line.state_.is_new for line in order.lines)

        _add(order)

        assert [stored.name for stored in _stored(Order)] == ["fresh"]
        assert _stored_names(Line) == {"a", "b"}

    def test_changed_name_is_stored(self):
        order = _stored_order()
        order.name = "changed"

        _add_and_roll_back(order)
        _add(order)

        assert current_domain.repository_for(Order).get(order.id).name == "changed"

    def test_fact_event_is_removed_and_raised_once_on_retry(self, test_domain):
        ticket = Ticket()

        _add_and_roll_back(ticket)

        assert ticket._events == []

        with UnitOfWork():
            _add(ticket)

        stream = f"{Ticket.meta_.stream_category}-fact-{ticket.id}"
        assert len(test_domain.event_store.read(stream)) == 1

    def test_event_raised_after_the_save_stays(self):
        ticket = Ticket()

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            _add(ticket)
            [fact_event] = ticket._events
            ticket._events.append("raised later")
            raise RuntimeError("abort")

        assert fact_event not in ticket._events
        assert ticket._events == ["raised later"]

    def test_events_raised_around_a_removed_fact_event_keep_distinct_ids(self):
        ticket = Ticket()
        with UnitOfWork():
            _add(ticket)
        ticket.title = "changed"

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            _add(ticket)
            ticket.raise_(TicketTouched(title="first"))
            raise RuntimeError("abort")
        ticket.raise_(TicketTouched(title="second"))

        ids = [event._metadata.headers.id for event in ticket._events]
        assert len(ids) == 2
        assert len(set(ids)) == 2

    def test_name_an_enricher_sets_is_stored_after_its_trigger_is_undone(
        self, test_domain
    ):
        order = _stored_order()
        test_domain.register_aggregate_enricher(
            lambda aggregate: setattr(aggregate, "name", "enriched")
        )

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            _line(order, "b").name = "b2"
            _add(order)
            order.lines.remove(_line(order, "b2"))
            raise RuntimeError("abort")
        test_domain._aggregate_enrichers.clear()
        _add(order)

        assert current_domain.repository_for(Order).get(order.id).name == "enriched"

    def test_line_added_after_the_save_is_kept(self):
        order = _stored_order()

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            _remove_line_a(order)
            _add(order)
            order.lines.append(Line(name="c"))
            raise RuntimeError("abort")

        _add(order)

        assert _stored_names(Line) == {"b", "c"}
        assert _stored(Part) == []

    def test_line_added_and_removed_between_two_saves_is_never_stored(self):
        order = _stored_order()
        line_c = Line(name="c")

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            order.lines.append(line_c)
            _add(order)
            order.lines.remove(line_c)
            _add(order)
            raise RuntimeError("abort")

        assert line_c.state_.is_new
        _add(order)

        assert _stored_names(Line) == {"a", "b"}

    def test_line_added_by_a_second_save_is_stored(self):
        order = _stored_order()

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            _remove_line_a(order)
            _add(order)
            order.lines.append(Line(name="c"))
            _add(order)
            raise RuntimeError("abort")

        _add(order)

        assert _stored_names(Line) == {"b", "c"}

    def test_line_added_removed_and_added_again_is_stored_once(self):
        order = _stored_order()
        line_c = Line(name="c")

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            order.lines.append(line_c)
            _add(order)
            order.lines.remove(line_c)
            order.lines.append(line_c)
            raise RuntimeError("abort")

        _add(order)

        assert sorted(line.name for line in _stored(Line)) == ["a", "b", "c"]

    def test_part_moved_to_another_line_and_removed_there_is_deleted(self):
        order = _stored_order()
        line_a, line_b = _line(order, "a"), _line(order, "b")
        part_x = line_a.parts[0]

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            line_a.parts.remove(part_x)
            line_b.parts.append(part_x)
            _add(order)
            line_b.parts.remove(part_x)
            raise RuntimeError("abort")

        assert part_x.state_.is_persisted
        assert part_x.id in line_b._temp_cache["parts"].removed
        _add(order)

        assert _stored(Part) == []

    def test_second_save_keeps_the_flags_from_before_the_first(self):
        order = _stored_order()
        line_c = Line(name="c")

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            order.lines.append(line_c)
            _add(order)
            line_c.name = "c2"
            _add(order)
            raise RuntimeError("abort")

        assert _flags(line_c) == (True, False, False)
        _add(order)
        assert _stored_names(Line) == {"a", "b", "c2"}

    def test_stored_line_updated_then_removed_is_deleted(self):
        order = _stored_order()
        line_b = _line(order, "b")

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            line_b.name = "b2"
            _add(order)
            order.lines.remove(line_b)
            raise RuntimeError("abort")

        _add(order)

        assert _stored_names(Line) == {"a"}

    def test_name_changed_after_the_save_is_stored(self):
        order = _stored_order()
        line_a = _line(order, "a")

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            line_a.name = "a2"
            _add(order)
            order.name = "changed"
            order.lines.remove(line_a)
            raise RuntimeError("abort")

        _add(order)

        assert current_domain.repository_for(Order).get(order.id).name == "changed"
        assert _stored_names(Line) == {"b"}

    def test_name_changed_and_saved_by_a_second_save_is_stored(self):
        order = _stored_order()

        line_a = _line(order, "a")

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            line_a.name = "a2"
            _add(order)
            order.name = "changed"
            _add(order)
            order.lines.remove(line_a)
            raise RuntimeError("abort")

        _add(order)

        assert current_domain.repository_for(Order).get(order.id).name == "changed"
        assert _stored_names(Line) == {"b"}

    def test_stored_line_removed_and_added_back_stays_recorded_as_updated(self):
        order = _stored_order()
        line_b = _line(order, "b")

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            line_b.name = "b2"
            _add(order)
            order.lines.remove(line_b)
            order.lines.append(line_b)
            assert line_b.id in order._temp_cache["lines"].updated
            raise RuntimeError("abort")

        assert line_b.id in order._temp_cache["lines"].updated
        _add(order)
        assert sorted(line.name for line in _stored(Line)) == ["a", "b2"]

    def test_added_line_updated_after_the_save_is_stored_once(self):
        order = _stored_order()
        line_c = Line(name="c")

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            order.lines.append(line_c)
            _add(order)
            line_c.name = "c2"
            raise RuntimeError("abort")

        _add(order)

        assert sorted(line.name for line in _stored(Line)) == ["a", "b", "c2"]

    def test_added_line_updated_by_a_second_save_is_stored_once(self):
        order = _stored_order()
        line_c = Line(name="c")

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            order.lines.append(line_c)
            _add(order)
            line_c.name = "c2"
            _add(order)
            raise RuntimeError("abort")

        _add(order)

        assert sorted(line.name for line in _stored(Line)) == ["a", "b", "c2"]


class TestChildThatGetsItsIdentifierAfterItIsAdded:
    """A tracker keys a child with no identifier by ``None``, and keeps that key when the child gets one."""

    def _stored_cart(self):
        cart = Cart()
        _add(cart)
        return current_domain.repository_for(Cart).get(cart.id)

    def _add_item(self, cart):
        item = Item(name="i1")
        assert item.number is None
        cart.items.append(item)
        item.number = "I-1"
        return item

    def test_item_added_and_removed_between_two_saves_is_never_stored(self):
        cart = self._stored_cart()

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            item = self._add_item(cart)
            _add(cart)
            cart.items.remove(item)
            _add(cart)
            raise RuntimeError("abort")

        _add(cart)

        assert _stored(Item) == []

    def test_item_updated_by_a_second_save_is_stored_once(self):
        cart = self._stored_cart()

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            item = self._add_item(cart)
            _add(cart)
            item.name = "i2"
            _add(cart)
            raise RuntimeError("abort")

        _add(cart)

        assert [stored.name for stored in _stored(Item)] == ["i2"]


class TestOtherWrites:
    def test_created_object_is_new_again_and_stored_on_retry(self):
        dao = current_domain.repository_for(Tally)._dao

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            tally = dao.create(name="created")
            raise RuntimeError("abort")

        assert tally.state_.is_new
        _add(tally)
        assert [stored.name for stored in _stored(Tally)] == ["created"]

    def test_object_saved_if_absent_is_new_again_and_stored_on_retry(self):
        tally = Tally(name="claimed")

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            assert current_domain.repository_for(Tally)._dao.save_if_absent(tally)
            raise RuntimeError("abort")

        assert tally.state_.is_new
        _add(tally)
        assert [stored.name for stored in _stored(Tally)] == ["claimed"]


class TestNoteMerge:
    def test_note_unset_after_its_replacement_was_saved_is_deleted(self):
        order = _stored_order()

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            _replace_note(order)
            _add(order)
            order.note = None
            raise RuntimeError("abort")

        _add(order)

        assert _stored(Note) == []

    def test_note_replaced_twice_keeps_the_last(self):
        order = _stored_order()

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            _replace_note(order)
            _add(order)
            order.note = Note(text="n3")
            raise RuntimeError("abort")

        _add(order)

        assert {note.text for note in _stored(Note)} == {"n3"}

    def test_stored_note_assigned_back_stays(self):
        order = _stored_order()
        note_n1 = order.note

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            _replace_note(order)
            _add(order)
            order.note = note_n1
            raise RuntimeError("abort")

        _add(order)

        assert {note.text for note in _stored(Note)} == {"n1"}

    def test_added_note_unset_after_the_save_is_never_stored(self):
        order = Order(name="o")
        _add(order)
        order = current_domain.repository_for(Order).get(order.id)

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            order.note = Note(text="n2")
            _add(order)
            order.note = None
            raise RuntimeError("abort")

        _add(order)

        assert _stored(Note) == []

    def test_added_note_replaced_after_the_save_stores_the_last(self):
        order = Order(name="o")
        _add(order)
        order = current_domain.repository_for(Order).get(order.id)

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            order.note = Note(text="n2")
            _add(order)
            order.note = Note(text="n3")
            raise RuntimeError("abort")

        _add(order)

        assert {note.text for note in _stored(Note)} == {"n3"}

    def test_stored_note_edited_then_unset_is_deleted(self):
        order = _stored_order()
        note_n1 = order.note

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            _edit_and_save_twice(order, note_n1, "edited")
            order.note = None
            raise RuntimeError("abort")

        _add(order)

        assert _stored(Note) == []

    def test_stored_note_edited_twice_stores_the_last_edit(self):
        order = _stored_order()
        note_n1 = order.note

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            _edit_and_save_twice(order, note_n1, "e1")
            note_n1.text = "e2"
            order.note = note_n1
            raise RuntimeError("abort")

        _add(order)

        assert {note.text for note in _stored(Note)} == {"e2"}


def _edit_and_save_twice(order, note, text):
    """Edit the stored ``note`` in place, assign it back and save the order, twice.

    Each save writes the note from its change record and clears that record.
    """
    for _ in range(2):
        note.text = text
        order.note = note
        assert order._temp_cache["note"].change == "UPDATED"
        _add(order)
        assert order._temp_cache["note"].change is None


class TestNoRestore:
    def test_commit_keeps_the_saved_state(self):
        order = _stored_order()
        _remove_line_a(order)
        line_a = order._temp_cache["lines"].removed.copy().popitem()[1]

        with UnitOfWork():
            _add(order)

        assert line_a.state_.is_destroyed
        assert not order._temp_cache["lines"].removed
        _assert_line_a_removed()

    def test_provider_without_transactions_keeps_the_flags_the_save_set(
        self, test_domain
    ):
        order = _stored_order()
        line_a = _line(order, "a")
        _remove_line_a(order)
        order.name = "changed"
        provider_cls = type(test_domain.databases["default"])

        # Committing on rollback makes the memory session behave like a store
        # without transactions, where the write has already landed.
        with (
            patch.object(
                provider_cls,
                "capabilities",
                new_callable=PropertyMock,
                return_value=DatabaseCapabilities.BASIC_STORAGE,
            ),
            patch.object(MemorySession, "rollback", MemorySession.commit),
        ):
            _add_and_roll_back(order)

        assert _flags(order) == (False, False, False)
        assert _flags(line_a) == (False, False, True)
        assert not order._temp_cache["lines"].removed

    def test_provider_without_transactions_keeps_the_fact_event(self, test_domain):
        ticket = Ticket()
        provider_cls = type(test_domain.databases["default"])

        with (
            patch.object(
                provider_cls,
                "capabilities",
                new_callable=PropertyMock,
                return_value=DatabaseCapabilities.BASIC_STORAGE,
            ),
            patch.object(MemorySession, "rollback", MemorySession.commit),
        ):
            _add_and_roll_back(ticket)

        assert len(ticket._events) == 1
        assert ticket.state_.is_persisted

    def test_provider_that_committed_before_a_later_failure_keeps_the_saved_state(
        self, test_domain
    ):
        test_domain.config["databases"]["secondary"] = {"provider": "memory"}
        test_domain._initialize()
        test_domain.register(Counter)
        test_domain.init(traverse=False)
        tally, counter = Tally(), Counter()
        original_commit = MemorySession.commit

        def fail_on_secondary(session):
            if session._provider.name == "secondary":
                raise RuntimeError("secondary down")
            original_commit(session)

        with (
            patch.object(MemorySession, "commit", autospec=True) as commit,
            pytest.raises(TransactionError, match="secondary down"),
            UnitOfWork(),
        ):
            commit.side_effect = fail_on_secondary
            _add(tally)
            test_domain.repository_for(Counter).add(counter)

        # The default provider committed before the secondary failed.
        assert tally.state_.is_persisted
        assert counter.state_.is_new
        _add(tally)
        assert len(_stored(Tally)) == 1

    def test_nested_rollback_leaves_the_restore_to_the_outermost(self):
        order = _stored_order()
        _remove_line_a(order)

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            with pytest.raises(RuntimeError, match="inner"), UnitOfWork():
                _add(order)
                raise RuntimeError("inner")
            assert not order._temp_cache["lines"].removed
            raise RuntimeError("abort")

        _add(order)

        _assert_line_a_removed()


@pytest.mark.database
@pytest.mark.transactional
class TestRetryAfterRollbackOnDatabase:
    @pytest.mark.parametrize(
        ("change", "check"),
        [
            (_remove_line_a, _assert_line_a_removed),
            (_unset_note, _assert_note_removed),
            (_replace_note, _assert_note_replaced),
            (_remove_part_x, _assert_part_x_removed),
        ],
    )
    def test_retry_writes_the_change(self, change, check):
        order = _stored_order()
        change(order)

        _add_and_roll_back(order)
        _add(order)

        check()

    def test_new_order_is_stored_on_retry(self):
        order = Order(name="fresh", lines=[Line(name="a"), Line(name="b")])

        _add_and_roll_back(order)

        assert order.state_.is_new
        assert all(line.state_.is_new for line in order.lines)

        _add(order)

        assert [stored.name for stored in _stored(Order)] == ["fresh"]
        assert _stored_names(Line) == {"a", "b"}

    def test_objects_saved_in_one_batch_are_new_again_and_stored_on_retry(self):
        tallies = [Tally(name="t1"), Tally(name="t2")]

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            current_domain.repository_for(Tally)._dao._save_all_if_absent(tallies)
            raise RuntimeError("abort")

        assert [tally.state_.is_new for tally in tallies] == [True, True]
        for tally in tallies:
            _add(tally)
        assert _stored_names(Tally) == {"t1", "t2"}
