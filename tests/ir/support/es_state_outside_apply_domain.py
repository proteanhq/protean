"""The rule parses this source and runs none of it, so the methods that change state outside `@apply` never raise here."""

from collections.abc import Callable
from typing import Any, Self

from protean import Aggregate, Entity, Event, ValueObject
from protean.core.aggregate import apply
from protean.core.aggregate import apply as on_event
from protean.fields import (
    Dict,
    Float,
    HasMany,
    Identifier,
    List,
    String,
    ValueObjectList,
)
from protean.fields import ValueObject as ValueObjectField


class AccountOpened(Event, part_of="Account"):
    account_id = Identifier()
    name = String(max_length=50)


class AccountRenamed(Event, part_of="Account"):
    account_id = Identifier()
    name = String(max_length=50)


class NicknameSet(Event, part_of="Account"):
    account_id = Identifier()
    nickname = String(max_length=50)


class AccountRestored(Event, part_of="Account"):
    account_id = Identifier()
    nickname = String(max_length=50)


class AccountReloaded(Event, part_of="Account"):
    account_id = Identifier()
    nickname = String(max_length=50)


class NoteTaken(Event, part_of="Account"):
    account_id = Identifier()
    note = String(max_length=50)


class EntriesImported(Event, part_of="Account"):
    account_id = Identifier()
    name = String(max_length=50)
    labels = List(content_type=String)


class EntryReopened(Event, part_of="Account"):
    account_id = Identifier()
    entry_id = Identifier()


class _Hooks:
    """A decorator named ``apply`` that is not Protean's."""

    @staticmethod
    def apply[F](fn: F) -> F:
        return fn


hooks = _Hooks()


class EntryAdded(Event, part_of="Account"):
    account_id = Identifier()
    entry_id = Identifier()
    label = String(max_length=50)


class Note(Entity, part_of="Entry"):
    text = String(max_length=50)

    def reword(self, text: str) -> None:
        self.text = text


class Amount(ValueObject):
    value = Float()


class Entry(Entity, part_of="Account"):
    label = String(max_length=50)
    notes = HasMany(Note)

    def relabel(self, label: str) -> None:
        self.label = label

    def tidy(self, label: str) -> None:
        self.label = label.strip()

    def close(self) -> None:
        self.label = "closed"

    def update(self, label: str) -> None:
        self.label = label

    def title(self) -> None:
        self.label = self.label.title()

    def archive(self) -> None:
        self.label = "archived"

    def capitalize(self) -> None:
        self.label = self.label.capitalize()

    def casefold(self) -> None:
        self.label = self.label.casefold()

    def lower(self) -> None:
        self.label = self.label.lower()

    def clear(self) -> None:
        self.label = ""

    def reopen(self) -> None:
        self.label = "open"

    def move(self, account_id: str) -> None:
        self.account_id = account_id


class Account(Aggregate, event_sourced=True):
    name = String(max_length=50)
    nickname = String(max_length=50)
    balance = Float(default=0.0)
    tags = List(content_type=String)
    meta = Dict()
    amounts = ValueObjectList(content_type=ValueObjectField(Amount))
    entries = HasMany(Entry)

    def rename(self, name: str) -> None:
        self.name = name

    def deposit(self, amount: float) -> None:
        self.balance += amount

    def forget_nickname(self) -> None:
        del self.nickname

    def record_entry(self, entry: Entry) -> None:
        self.add_entries(entry)

    def drop_entry(self, entry: Entry) -> None:
        self.remove_entries(entry)

    def rename_twice(self, name: str) -> None:
        self.name = name
        self.name = name.upper()

    def rename_both(self, name: str, nickname: str) -> None:
        self.name, self.nickname = name, nickname

    def rename_annotated(self, name: str) -> None:
        self.name: str = name

    def tidy(self, name: str) -> None:
        self.name = name.strip()

    def rename_by_setattr(self, name: str) -> None:
        setattr(self, "name", name)

    def tag(self, tag: str) -> None:
        self.tags.append(tag)

    def annotate(self, key: str, value: str) -> None:
        self.meta.update({key: value})

    def retag(self, tag: str) -> None:
        self.tags[0] = tag

    def forget(self, key: str) -> None:
        del self.meta[key]

    def annotate_nested(self, value: str) -> None:
        self.meta["history"].append(value)

    def sort_entries(self) -> None:
        self.entries.sort(key=lambda entry: entry.label)

    def add_amount(self, value: float) -> None:
        self.amounts.append(Amount(value=value))

    def open(self, name: str) -> None:
        self.raise_(AccountOpened(account_id=self.id, name=name))

    def total(self) -> float:
        doubled = self.balance * 2
        return doubled

    def remember(self, value: str) -> None:
        self._last_seen = value

    def rename_other(self, other: "Account", name: str) -> None:
        other.name = name

    def record_for(self, other: "Account", entry: Entry) -> None:
        other.add_entries(entry)

    def record_as(self, other: "Account", entry: Entry) -> None:
        self = other  # noqa: PLW0642
        self.add_entries(entry)

    def rename_as(self, other: "Account", name: str) -> None:
        self = other  # noqa: PLW0642
        self.name = name

    def tag_other(self, other: "Account", tag: str) -> None:
        other.tags.append(tag)

    def tag_as(self, other: "Account", tag: str) -> None:
        self = other  # noqa: PLW0642
        self.tags.append(tag)

    def tag_later(self, tag: str) -> Callable[[], None]:
        def later() -> None:
            self.tags.append(tag)

        return later

    def tag_lazily(self, tag: str) -> Callable[[], None]:
        return lambda: self.tags.append(tag)

    def retag_all(self, tag: str) -> None:
        self.tags.append(tag)
        self.tags = [tag]

    def model_post_init(self, context: Any, /) -> None:
        super().model_post_init(context)
        self.nickname = "new"

    def __enter__(self) -> Self:
        self.nickname = "busy"
        return self

    @classmethod
    def blank(cls) -> "Account":
        cls.name = "blank"
        return cls()

    @staticmethod
    def describe(account: "Account") -> str:
        account.name = "described"
        return "account"

    @apply
    def opened(self, event: AccountOpened) -> None:
        self.name = event.name.title()
        self.meta.update({"opened": event.name})
        self._set_balance(0.0)
        self._first_step()
        self._ping(3)

    @apply
    def entry_added(self, event: EntryAdded) -> None:
        entry = Entry(id=event.entry_id, label=event.label)
        entry.tidy(event.label)
        self.add_entries(entry)
        self.entries[-1].close()
        self._archive(entry)

    def _archive(self, entry: Entry) -> None:
        entry.archive()

    @apply
    def note_taken(self, *, event: NoteTaken) -> None:
        self.nickname = event.note.capitalize()

    @apply
    def entries_imported(self, event: EntriesImported) -> None:
        self.nickname = event.name.strip().casefold()
        self.name = event.labels[0].lower()
        self.meta.get("imported").clear()

    @apply
    def entry_reopened(self, event: EntryReopened) -> None:
        event = self.entries[0]
        event.reopen()

    @apply
    def __restored(self, event: AccountRestored) -> None:
        self.nickname = event.nickname

    @on_event
    def __reloaded(self, event: AccountReloaded) -> None:
        self.nickname = event.nickname

    @hooks.apply
    def __hooked(self, note: str) -> None:
        self.nickname = note

    @apply
    def renamed(self, event: AccountRenamed) -> None:
        account = self
        self = account  # noqa: PLW0642
        self._rename_from_event(event.name)

    def _rename_from_event(self, name: str) -> None:
        self.name = name

    @on_event
    def nickname_set(self, event: NicknameSet) -> None:
        self.nickname = event.nickname

    @hooks.apply
    def audit(self, note: str) -> None:
        self.nickname = note

    def _set_balance(self, amount: float) -> None:
        self.balance = amount

    def _first_step(self) -> None:
        self._second_step()

    def _second_step(self) -> None:
        self.nickname = ""

    def _ping(self, count: int) -> None:
        if count:
            self._pong(count - 1)

    def _pong(self, count: int) -> None:
        self.balance = float(count)
        self._ping(count)


class Wallet(Aggregate):
    balance = Float(default=0.0)

    def deposit(self, amount: float) -> None:
        self.balance += amount


class Basket(Aggregate, event_sourced=True):
    items = List(content_type=String)
    labels = Dict()

    def append_item(self, item: str) -> None:
        self.items.append(item)

    def clear_items(self) -> None:
        self.items.clear()

    def extend_items(self, items: list[str]) -> None:
        self.items.extend(items)

    def insert_item(self, item: str) -> None:
        self.items.insert(0, item)

    def pop_item(self) -> None:
        self.items.pop()

    def popitem_label(self) -> None:
        self.labels.popitem()

    def remove_item(self, item: str) -> None:
        self.items.remove(item)

    def reverse_items(self) -> None:
        self.items.reverse()

    def setdefault_label(self, key: str, value: str) -> None:
        self.labels.setdefault(key, value)

    def sort_items(self) -> None:
        self.items.sort()

    def update_labels(self, labels: dict[str, str]) -> None:
        self.labels.update(labels)


class LedgerOpened(Event, part_of="Ledger"):
    ledger_id = Identifier()
    name = String(max_length=50)


class LedgerLine(Entity, part_of="Ledger"):
    memo = String(max_length=50)

    def amend(self, memo: str) -> None:
        self.memo = memo


class LedgerNote(
    Entity, part_of="Ledger", suppress_checks=["ES_STATE_CHANGED_OUTSIDE_APPLY"]
):
    text = String(max_length=50)

    def reword(self, text: str) -> None:
        self.text = text


class Ledger(
    Aggregate, event_sourced=True, suppress_checks=["ES_STATE_CHANGED_OUTSIDE_APPLY"]
):
    name = String(max_length=50)
    lines = HasMany(LedgerLine)
    notes = HasMany(LedgerNote)

    def rename(self, name: str) -> None:
        self.name = name

    @apply
    def opened(self, event: LedgerOpened) -> None:
        self.name = event.name


class BaseLedger(Aggregate, event_sourced=True):
    """Registered ``abstract`` by the test that reads it."""

    name = String(max_length=50)

    def rename(self, name: str) -> None:
        self.name = name
