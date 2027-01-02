"""Tests for how the Unit of Work forgets the writes that a savepoint undid."""

import pytest

from protean import UnitOfWork
from protean.core.aggregate import Aggregate
from protean.core.unit_of_work import _StateUndo
from protean.fields.tempdata import HasManyChanges
from protean.infra.dao import _HeldBefore


class Parcel(Aggregate):
    label: str


class Shipment(Aggregate):
    label: str


@pytest.fixture
def uow(test_domain):
    test_domain.register(Parcel)
    test_domain.register(Shipment)
    test_domain.init(traverse=False)
    uow = UnitOfWork()
    uow.start()
    yield uow
    uow.rollback()


def _fail_after_a_write(uow, before, error=RuntimeError):
    with pytest.raises(error):
        with uow._undo_write_records_on_failure("default", before):
            uow._record_write("default", Shipment)
            raise error


@pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
def test_a_provider_without_an_earlier_write_has_no_entry_after_a_failure(uow, error):
    _fail_after_a_write(uow, uow._written_classes("default"), error)

    assert dict(uow._written) == {}


def test_a_failure_keeps_the_classes_written_before_the_block(uow):
    uow._record_write("default", Parcel)

    _fail_after_a_write(uow, uow._written_classes("default"))

    assert dict(uow._written) == {"default": {Parcel}}


def test_a_failure_keeps_the_writes_of_another_provider(uow):
    with pytest.raises(RuntimeError):
        with uow._undo_write_records_on_failure("default", frozenset()):
            uow._record_write("default", Shipment)
            uow._record_write("other", Parcel)
            raise RuntimeError

    assert dict(uow._written) == {"other": {Parcel}}


def test_a_block_that_succeeds_keeps_its_writes(uow):
    with uow._undo_write_records_on_failure("default", frozenset()):
        uow._record_write("default", Shipment)

    assert uow._written_classes("default") == {Shipment}


def test_reading_the_written_classes_adds_no_entry(uow):
    assert uow._written_classes("default") == frozenset()

    assert dict(uow._written) == {}


def test_a_return_to_a_mark_drops_the_later_trackers_of_one_provider(uow):
    undo = _StateUndo()
    early, late, other = (Parcel(label=name) for name in ("early", "late", "other"))
    undo.record_tracker("default", early, "items", HasManyChanges())
    undo.record_tracker("other", other, "items", HasManyChanges())
    mark = undo.mark()
    for provider_name, entity in (
        ("default", early),
        ("default", late),
        ("other", other),
    ):
        undo.record_tracker(provider_name, entity, "items", HasManyChanges())

    undo.return_to(mark, "default", {id(early), id(late)})

    counts = {key: len(copies) for key, (_, _, copies) in undo._trackers.items()}
    assert counts == {(id(early), "items"): 1, (id(other), "items"): 2}


def test_an_earlier_saved_object_takes_back_its_flags_from_the_mark(uow):
    parcel = Parcel(label="first")
    undo = uow._state_undo
    undo.record_flags("default", parcel)
    parcel.state_._mark_saved()
    parcel.state_.number_save()
    last_save = parcel.state_.last_save
    mark = undo.mark()
    parcel.label = "second"
    undo.record_flags("default", parcel)
    parcel.state_._mark_saved()
    parcel.state_.number_save()

    undo.return_to(mark, "default", ())

    assert parcel.state_.is_persisted
    assert parcel.state_.is_changed
    assert parcel.state_.last_save == last_save


def test_an_object_with_no_save_since_the_mark_keeps_its_flags(uow):
    parcel = Parcel(label="first")
    undo = uow._state_undo
    undo.record_flags("default", parcel)
    mark = undo.mark()
    # A save outside the Unit of Work marks the object and records nothing.
    parcel.state_._mark_saved()
    parcel.state_.number_save()
    last_save = parcel.state_.last_save

    undo.return_to(mark, "default", ())

    assert parcel.state_.is_persisted
    assert not parcel.state_.is_changed
    assert parcel.state_.last_save == last_save


def test_a_held_aggregate_is_new_again_after_an_undone_save(uow):
    parcel = Parcel(label="first")
    held = _HeldBefore.capture(parcel)
    parcel.label = "second"
    parcel.state_._mark_saved()
    parcel.state_.number_save()

    held.restore()

    assert parcel.label == "first"
    assert parcel.state_.is_new
    assert not parcel.state_.is_changed
    assert parcel.state_.last_save == 0
