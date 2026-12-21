"""A child's ``on="save"`` fields move only with the assignments an ``@apply`` handler completes."""

import contextlib
import datetime
from datetime import UTC, timedelta

import pytest

from protean import Aggregate, Entity, Event, apply
from protean.exceptions import ValidationError
from protean.fields import DateTime, HasMany, Identifier, String, timestamp
from tests.shared import FrozenClock

T1 = datetime.datetime(2026, 3, 1, 9, 30, tzinfo=UTC)
LATER = datetime.datetime(2031, 1, 1, tzinfo=UTC)
CHOSEN = datetime.datetime(2025, 6, 1, 12, 0, tzinfo=UTC)


class BookShelved(Event, part_of="Shelf"):
    shelf_id: Identifier(identifier=True)
    book_id: Identifier()


class BookChecked(Event, part_of="Shelf"):
    shelf_id: Identifier(identifier=True)
    book_id: Identifier()
    title: String()
    checked_at: DateTime()


class BookRetitled(Event, part_of="Shelf"):
    shelf_id: Identifier(identifier=True)
    book_id: Identifier()
    title: String()


class BookRestamped(Event, part_of="Shelf"):
    shelf_id: Identifier(identifier=True)
    book_id: Identifier()
    title: String()


class Book(Entity):
    title: String(max_length=5)
    updated_at: datetime.datetime = timestamp(on="save")
    checked_at: datetime.datetime = timestamp(on="save")


class Shelf(Aggregate, event_sourced=True):
    books = HasMany(Book)

    @apply
    def shelved(self, event: BookShelved):
        self.id = event.shelf_id
        self.add_books(Book(id=event.book_id, title="a"))

    @apply
    def checked(self, event: BookChecked):
        book = self.get_one_from_books(id=event.book_id)
        book.checked_at = event.checked_at
        book.title = event.title

    @apply
    def retitled(self, event: BookRetitled):
        book = self.get_one_from_books(id=event.book_id)
        with contextlib.suppress(ValidationError):
            book.title = event.title

    @apply
    def restamped(self, event: BookRestamped):
        book = self.get_one_from_books(id=event.book_id)
        with contextlib.suppress(ValidationError):
            book.checked_at = "not a time"
        book.title = event.title


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Shelf)
    test_domain.register(Book, part_of=Shelf)
    for event in (BookShelved, BookChecked, BookRetitled, BookRestamped):
        test_domain.register(event)
    test_domain.init(traverse=False)
    test_domain.clock = FrozenClock(T1)


def _time(event):
    return event._metadata.headers.time


def _shelf_with_a_book(test_domain):
    shelf = Shelf._create_new()
    shelf.raise_(BookShelved(shelf_id=shelf.id, book_id="b1"))
    test_domain.clock.advance(timedelta(minutes=5))
    return shelf


def _book(shelf):
    return shelf.get_one_from_books(id="b1")


def _rebuilt(test_domain, shelf):
    test_domain.clock = FrozenClock(LATER)
    return Shelf.from_events(list(shelf._events))


def test_an_explicit_save_time_moves_the_other_save_time(test_domain):
    shelf = _shelf_with_a_book(test_domain)

    shelf.raise_(
        BookChecked(shelf_id=shelf.id, book_id="b1", title="b", checked_at=CHOSEN)
    )
    checked = _time(shelf._events[-1])

    for current in (shelf, _rebuilt(test_domain, shelf)):
        assert _book(current).checked_at == CHOSEN
        assert _book(current).updated_at == checked


def test_a_rejected_field_assignment_keeps_the_save_times(test_domain):
    shelf = _shelf_with_a_book(test_domain)
    shelved = _time(shelf._events[-1])

    shelf.raise_(BookRetitled(shelf_id=shelf.id, book_id="b1", title="too long"))

    for current in (shelf, _rebuilt(test_domain, shelf)):
        assert _book(current).title == "a"
        assert _book(current).updated_at == shelved
        assert _book(current).checked_at == shelved


def test_a_rejected_save_time_assignment_lets_a_later_field_move_the_times(
    test_domain,
):
    shelf = _shelf_with_a_book(test_domain)

    shelf.raise_(BookRestamped(shelf_id=shelf.id, book_id="b1", title="b"))
    restamped = _time(shelf._events[-1])

    for current in (shelf, _rebuilt(test_domain, shelf)):
        assert _book(current).title == "b"
        assert _book(current).updated_at == restamped
        assert _book(current).checked_at == restamped
