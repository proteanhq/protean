"""The fact event of an aggregate after an ``add`` fails past the root save (#3070)."""

import copy
from unittest.mock import PropertyMock, patch

import pytest

from protean import Aggregate, Entity, Event, Repository
from protean.adapters.database.memory import MemorySession
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ExpectedVersionError
from protean.fields import field
from protean.port.database import DatabaseCapabilities
from protean.utils.globals import current_domain

_MODULE = "tests.unit_of_work.test_fact_event_after_failed_child_save"


class Order(Aggregate, fact_events=True):
    name: str = "o"
    lines: list["Line"] = field(default_factory=list)
    note: "Note | None" = None


class Line(Entity, part_of=Order):
    name: str = "l"
    tag: "Tag | None" = None


class Tag(Entity, part_of=Line):
    text: str = "t"


class Note(Entity, part_of=Order):
    text: str = "n"


class OrderTouched(Event, part_of=Order):
    name: str | None = None


class Cart(Aggregate):
    items: list["Item"] = field(default_factory=list)


class Item(Entity, part_of=Cart):
    name: str = "i"
    label: "Label | None" = None


class Label(Entity, part_of=Item):
    text: str = "b"


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (Order, Line, Tag, Note, OrderTouched, Cart, Item, Label):
        test_domain.register(element)
    test_domain.init(traverse=False)


@pytest.fixture
def no_transactions(test_domain):
    """Make the memory provider keep every write of a Unit of Work that rolls back."""
    with (
        patch.object(
            type(test_domain.databases["default"]),
            "capabilities",
            new_callable=PropertyMock,
            return_value=DatabaseCapabilities.BASIC_STORAGE,
        ),
        patch.object(MemorySession, "rollback", MemorySession.commit),
    ):
        yield


def _repo(cls=Order):
    return current_domain.repository_for(cls)


def _facts(order):
    messages = current_domain.event_store.read(
        f"{Order.meta_.stream_category}-fact-{order.id}"
    )
    return [message.to_domain_object() for message in messages]


def _children(order):
    """Return the lines, their tags and the note of an order or of its fact event."""
    lines = sorted(
        (line.id, line.name, line.tag and (line.tag.id, line.tag.text))
        for line in order.lines
    )
    return lines, order.note and (order.note.id, order.note.text)


def _stored_order(*, line_tag=None, note=None):
    order = Order(lines=[Line(name="a", tag=line_tag)], note=note)
    _repo().add(order)
    return _repo().get(order.id)


def _fail_once(monkeypatch, method, child_cls):
    """Make the first ``method`` call for ``child_cls`` raise before it writes."""
    original = getattr(Repository, method)
    failures = []

    def failing(self, cls, item):
        if cls is child_cls and not failures:
            failures.append(item)
            raise RuntimeError("store down")
        original(self, cls, item)

    monkeypatch.setattr(Repository, method, failing)


def _fail_second_child(monkeypatch):
    """Make the second child write raise, after the first one is written."""
    original = Repository._persist_child
    calls = []

    def failing(self, cls, item):
        calls.append(item)
        if len(calls) == 2:
            raise RuntimeError("store down")
        original(self, cls, item)

    monkeypatch.setattr(Repository, "_persist_child", failing)


def _added_line():
    order = _stored_order()
    order.lines.append(Line(name="b"))
    return order


def _two_added_lines():
    order = _stored_order()
    order.lines.extend([Line(name="b"), Line(name="c")])
    return order


def _added_line_with_tag():
    order = _stored_order()
    order.lines.append(Line(name="b", tag=Tag(text="t1")))
    return order


def _replaced_line_with_the_same_id():
    order = _stored_order(line_tag=Tag(text="t1"))
    line = order.lines[0]
    order.lines.remove(line)
    order.lines.append(Line(id=line.id, name="b", tag=Tag(text="t2")))
    return order


def _added_line_and_note():
    order = _added_line()
    order.note = Note(text="n1")
    return order


def _removed_line():
    order = _stored_order()
    order.lines.remove(order.lines[0])
    return order


def _edited_line():
    order = _stored_order()
    order.lines[0].name = "a2"
    return order


def _set_note():
    order = _stored_order()
    order.note = Note(text="n1")
    return order


def _replaced_note():
    order = _stored_order(note=Note(text="n1"))
    order.note = Note(text="n2")
    return order


def _cleared_note():
    order = _stored_order(note=Note(text="n1"))
    order.note = None
    return order


def _set_tag():
    order = _stored_order()
    order.lines[0].tag = Tag(text="t1")
    return order


def _replaced_tag():
    order = _stored_order(line_tag=Tag(text="t1"))
    order.lines[0].tag = Tag(text="t2")
    return order


def _cleared_tag():
    order = _stored_order(line_tag=Tag(text="t1"))
    order.lines[0].tag = None
    return order


def _new_order_with_note():
    return Order(note=Note(text="n1"))


def _new_order_with_tagged_line():
    return Order(lines=[Line(name="a", tag=Tag(text="t1"))])


FAILED_CHILD_SAVES = [
    pytest.param(_added_line, "_persist_child", Line, id="line-added"),
    pytest.param(_removed_line, "_remove_child", Line, id="line-removed"),
    pytest.param(_edited_line, "_persist_child", Line, id="line-edited"),
    pytest.param(_set_note, "_persist_child", Note, id="note-set"),
    pytest.param(_replaced_note, "_persist_child", Note, id="note-replaced"),
    pytest.param(_replaced_note, "_remove_child", Note, id="replaced-note-deleted"),
    pytest.param(_cleared_note, "_remove_child", Note, id="note-cleared"),
    pytest.param(_set_tag, "_persist_child", Tag, id="tag-set"),
    pytest.param(_replaced_tag, "_persist_child", Tag, id="tag-replaced"),
    pytest.param(_cleared_tag, "_remove_child", Tag, id="tag-cleared"),
    pytest.param(_new_order_with_note, "_persist_child", Note, id="new-order"),
    # The failed save has already inserted the line in each case below.
    pytest.param(_added_line_with_tag, "_persist_child", Tag, id="added-line-tag"),
    pytest.param(_added_line_and_note, "_persist_child", Note, id="line-then-note"),
    pytest.param(_new_order_with_tagged_line, "_persist_child", Tag, id="new-line-tag"),
    pytest.param(
        _replaced_line_with_the_same_id, "_persist_child", Tag, id="same-id-line-tag"
    ),
]


def _assert_retry_stores_one_fact_event(order):
    """Check a failed ``add``, a repeated one, and a third one with no change."""
    before = len(_facts(order))

    with pytest.raises(RuntimeError, match="store down"):
        _repo().add(order)

    assert order._events == []
    assert len(_facts(order)) == before

    _repo().add(order)

    facts = _facts(order)
    assert len(facts) == before + 1
    assert _children(facts[-1]) == _children(order)
    assert _children(facts[-1]) == _children(_repo().get(order.id))

    _repo().add(order)

    assert len(_facts(order)) == before + 1


def _fail_first_enrichment(domain, error_cls=RuntimeError):
    calls = []

    def enricher(event, aggregate):
        calls.append(event)
        if len(calls) == 1:
            raise error_cls("store down")
        return {}

    domain.register_event_enricher(enricher)


@pytest.mark.usefixtures("no_transactions")
class TestProviderWithoutTransactions:
    @pytest.mark.parametrize(("change", "method", "child_cls"), FAILED_CHILD_SAVES)
    def test_retry_after_a_failed_child_save(
        self, monkeypatch, change, method, child_cls
    ):
        order = change()
        _fail_once(monkeypatch, method, child_cls)

        _assert_retry_stores_one_fact_event(order)

    def test_retry_after_the_second_added_line_fails(self, monkeypatch):
        order = _two_added_lines()
        _fail_second_child(monkeypatch)

        _assert_retry_stores_one_fact_event(order)

    def test_retry_after_an_enricher_raises(self, test_domain):
        order = _edited_line()
        _fail_first_enrichment(test_domain)

        _assert_retry_stores_one_fact_event(order)

    def test_aggregate_without_fact_events_is_due_none(self, monkeypatch):
        cart = Cart(items=[Item(name="a")])
        _repo(Cart).add(cart)
        cart = _repo(Cart).get(cart.id)
        cart.items[0].name = "b"
        _fail_once(monkeypatch, "_persist_child", Item)

        with pytest.raises(RuntimeError, match="store down"):
            _repo(Cart).add(cart)

        assert not cart.state_.is_changed
        assert not cart.state_.fact_event_due
        assert cart._events == []

    def _cart_with_an_unstored_label(self, monkeypatch, *, new_cart):
        """Return a cart whose failed save stored an added item and not its label."""
        if new_cart:
            cart = Cart(items=[Item(name="a", label=Label())])
        else:
            cart = Cart()
            _repo(Cart).add(cart)
            cart = _repo(Cart).get(cart.id)
            cart.items.append(Item(name="a", label=Label()))
        _fail_once(monkeypatch, "_persist_child", Label)
        with pytest.raises(RuntimeError, match="store down"):
            _repo(Cart).add(cart)
        assert _repo(Cart).get(cart.id).items[0].label is None
        return cart

    @pytest.mark.parametrize("new_cart", [False, True])
    def test_retry_without_fact_events_saves_the_root_with_the_grandchild(
        self, monkeypatch, new_cart
    ):
        cart = self._cart_with_an_unstored_label(monkeypatch, new_cart=new_cart)
        version = _repo(Cart).get(cart.id)._version

        _repo(Cart).add(cart)

        stored = _repo(Cart).get(cart.id)
        assert stored.items[0].label.text == "b"
        assert stored._version == version + 1

        _repo(Cart).add(cart)

        assert _repo(Cart).get(cart.id)._version == version + 1

    @pytest.mark.parametrize("new_cart", [False, True])
    def test_retry_without_fact_events_rejects_a_concurrent_update(
        self, monkeypatch, new_cart
    ):
        cart = self._cart_with_an_unstored_label(monkeypatch, new_cart=new_cart)
        other = _repo(Cart).get(cart.id)
        other.items.append(Item(name="c"))
        _repo(Cart).add(other)

        with pytest.raises(ExpectedVersionError):
            _repo(Cart).add(cart)

        labels = [item.label for item in _repo(Cart).get(cart.id).items]
        assert labels == [None, None]

    def test_a_replacement_removed_after_the_failed_save_is_deleted(self, monkeypatch):
        order = _replaced_line_with_the_same_id()
        _fail_once(monkeypatch, "_persist_child", Tag)
        with pytest.raises(RuntimeError, match="store down"):
            _repo().add(order)

        order.lines.remove(order.lines[0])
        _repo().add(order)

        assert _repo().get(order.id).lines == []
        assert _facts(order)[-1].lines == []

    @pytest.mark.parametrize(
        ("change", "sequence_id"),
        [(_edited_line, "2.1"), (_new_order_with_tagged_line, "1.1")],
    )
    def test_retry_gives_the_version_after_the_stored_one(
        self, monkeypatch, change, sequence_id
    ):
        order = change()
        _fail_once(monkeypatch, "_persist_child", Line)

        _assert_retry_stores_one_fact_event(order)

        assert _facts(order)[-1]._metadata.domain.sequence_id == sequence_id


class TestProviderThatUndoesWrites:
    def test_retry_gives_the_version_of_a_first_save(self, monkeypatch):
        order = _edited_line()
        _fail_once(monkeypatch, "_persist_child", Line)

        _assert_retry_stores_one_fact_event(order)

        assert _repo().get(order.id)._version == 1
        assert _facts(order)[-1]._metadata.domain.sequence_id == "1.1"

    def test_new_order_is_new_again(self, monkeypatch):
        order = _new_order_with_note()
        _fail_once(monkeypatch, "_persist_child", Note)

        with pytest.raises(RuntimeError, match="store down"):
            _repo().add(order)

        assert order.state_.is_new
        assert not order.state_.is_changed

        _repo().add(order)

        [fact] = _facts(order)
        assert fact._metadata.domain.sequence_id == "0.1"

    @pytest.mark.parametrize("in_caller_uow", [False, True])
    def test_a_rollback_leaves_the_root_unchanged(self, monkeypatch, in_caller_uow):
        order = _added_line()
        added = next(line for line in order.lines if line.name == "b")
        _fail_once(monkeypatch, "_persist_child", Line)

        with pytest.raises(RuntimeError, match="store down"):
            if in_caller_uow:
                with UnitOfWork():
                    _repo().add(order)
            else:
                _repo().add(order)

        assert not order.state_.is_changed

        order.lines.remove(added)
        _repo().add(order)

        assert len(_facts(order)) == 1
        assert _repo().get(order.id)._version == 0

    def test_a_rolled_back_retry_keeps_the_fact_event_due(self, monkeypatch):
        order = _set_note()
        _fail_once(monkeypatch, "_persist_child", Note)
        with UnitOfWork():
            with pytest.raises(RuntimeError, match="store down"):
                _repo().add(order)

        with pytest.raises(RuntimeError, match="caller failed"):
            with UnitOfWork():
                _repo().add(order)
                raise RuntimeError("caller failed")
        assert len(_facts(order)) == 1

        _repo().add(order)

        assert len(_facts(order)) == 2

    def test_a_caller_that_catches_the_error_and_commits_stores_no_fact_event(
        self, monkeypatch
    ):
        order = _added_line()
        _fail_once(monkeypatch, "_persist_child", Line)

        with UnitOfWork():
            with pytest.raises(RuntimeError, match="store down"):
                _repo().add(order)

        assert len(_facts(order)) == 1

    def test_retry_after_the_caller_commits_a_partly_stored_save(self, monkeypatch):
        order = _two_added_lines()
        _fail_second_child(monkeypatch)
        with UnitOfWork():
            with pytest.raises(RuntimeError, match="store down"):
                _repo().add(order)
        assert len(_repo().get(order.id).lines) == 2

        _repo().add(order)

        assert len(_facts(order)) == 2
        assert _children(_facts(order)[-1]) == _children(_repo().get(order.id))
        assert {line.name for line in _repo().get(order.id).lines} == {"a", "b", "c"}

    def test_retry_after_an_interrupt(self, test_domain):
        order = _edited_line()
        _fail_first_enrichment(test_domain, KeyboardInterrupt)
        with UnitOfWork():
            with pytest.raises(KeyboardInterrupt):
                _repo().add(order)

        _repo().add(order)

        assert len(_facts(order)) == 2

    @pytest.mark.parametrize("copier", [copy.copy, copy.deepcopy])
    def test_a_copy_is_due_the_fact_event(self, test_domain, copier):
        order = _edited_line()
        _fail_first_enrichment(test_domain)
        with UnitOfWork():
            with pytest.raises(RuntimeError, match="store down"):
                _repo().add(order)

        _repo().add(copier(order))

        assert len(_facts(order)) == 2

    def test_a_direct_save_keeps_the_fact_event_due(self, test_domain):
        order = _edited_line()
        _fail_first_enrichment(test_domain)
        with UnitOfWork():
            with pytest.raises(RuntimeError, match="store down"):
                _repo().add(order)
        _repo()._dao.save(order)

        _repo().add(order)

        assert len(_facts(order)) == 2

    def test_a_deleted_aggregate_is_due_no_fact_event(self, test_domain):
        order = _edited_line()
        _fail_first_enrichment(test_domain)
        with UnitOfWork():
            with pytest.raises(RuntimeError, match="store down"):
                _repo().add(order)
        _repo()._dao.delete(order)

        _repo().add(order)

        assert len(_facts(order)) == 1
        assert _repo().get_or_none(order.id) is None

    def test_an_enricher_that_edits_a_child_does_not_change_its_row(self, test_domain):
        order = _edited_line()

        def enricher(event, aggregate):
            aggregate.lines[0].name = "enriched"
            return {}

        test_domain.register_event_enricher(enricher)

        _repo().add(order)

        assert order.lines[0].name == "enriched"
        assert _repo().get(order.id).lines[0].name == "a2"

        _repo().add(order)

        assert _repo().get(order.id).lines[0].name == "enriched"

    def test_a_caller_that_catches_an_enricher_error_keeps_the_child_row(
        self, test_domain
    ):
        order = _edited_line()
        _fail_first_enrichment(test_domain)

        with UnitOfWork():
            with pytest.raises(RuntimeError, match="store down"):
                _repo().add(order)

        assert _repo().get(order.id).lines[0].name == "a2"
        assert len(_facts(order)) == 1

    def test_a_save_with_only_pending_events_raises_the_fact_event_that_is_due(
        self, test_domain
    ):
        order = _edited_line()
        _fail_first_enrichment(test_domain)
        with UnitOfWork():
            with pytest.raises(RuntimeError, match="store down"):
                _repo().add(order)
        order.raise_(OrderTouched(name="o"))

        _repo().add(order)

        assert len(_facts(order)) == 2

    def test_a_save_with_only_pending_events_raises_no_fact_event(self, test_domain):
        order = _stored_order()
        order.raise_(OrderTouched(name="o"))

        _repo().add(order)

        assert len(_facts(order)) == 1
        stream = f"{Order.meta_.stream_category}-{order.id}"
        assert len(test_domain.event_store.read(stream)) == 1


@pytest.mark.basic_storage
class TestOnDatabase:
    @pytest.mark.parametrize(("change", "method", "child_cls"), FAILED_CHILD_SAVES)
    def test_retry_after_a_failed_child_save(
        self, monkeypatch, change, method, child_cls
    ):
        order = change()
        _fail_once(monkeypatch, method, child_cls)

        _assert_retry_stores_one_fact_event(order)

    def test_retry_after_the_second_added_line_fails(self, monkeypatch):
        order = _two_added_lines()
        _fail_second_child(monkeypatch)

        _assert_retry_stores_one_fact_event(order)

    def test_retry_after_an_enricher_raises(self, test_domain):
        order = _edited_line()
        _fail_first_enrichment(test_domain)

        _assert_retry_stores_one_fact_event(order)
