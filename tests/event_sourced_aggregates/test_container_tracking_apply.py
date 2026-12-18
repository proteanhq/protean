"""An ``@apply`` handler changes a list field in place, on the live path and in replay."""

from uuid import uuid4

import pytest

from protean import Aggregate, Event
from protean.core.aggregate import apply
from protean.fields import Identifier, String, field


class BoardOpened(Event, part_of="Board"):
    board_id: Identifier(required=True)


class CardPinned(Event, part_of="Board"):
    board_id: Identifier(required=True)
    card: String(required=True)


class Board(Aggregate, event_sourced=True):
    board_id: Identifier(identifier=True)
    cards: list[str] = field(default_factory=list)

    @classmethod
    def open(cls, board_id: str) -> "Board":
        board = cls._create_new(board_id=board_id)
        board.raise_(BoardOpened(board_id=board_id))
        return board

    def pin(self, card: str) -> None:
        self.raise_(CardPinned(board_id=self.board_id, card=card))

    @apply
    def opened(self, event: BoardOpened) -> None:
        self.board_id = event.board_id
        self.cards = []

    @apply
    def pinned(self, event: CardPinned) -> None:
        self.cards.append(event.card)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (Board, BoardOpened, CardPinned):
        test_domain.register(element)
    test_domain.init(traverse=False)


@pytest.fixture
def board():
    board = Board.open(str(uuid4()))
    board.pin("a")
    board.pin("b")
    return board


def test_raise_applies_the_change(board):
    assert board.cards == ["a", "b"]


def test_from_events_applies_the_change(board):
    rebuilt = Board.from_events(board._events)

    assert rebuilt.cards == ["a", "b"]
    assert rebuilt._version == board._version


def test_rebuilt_aggregate_tracks_a_later_change(board):
    rebuilt = Board.from_events(board._events)
    rebuilt.state_.mark_saved()

    rebuilt.pin("c")

    assert rebuilt.cards == ["a", "b", "c"]
    assert rebuilt.state_.is_changed is True
