"""Tests for how the Unit of Work forgets the writes that a savepoint undid."""

import pytest

from protean import UnitOfWork
from protean.core.aggregate import Aggregate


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
