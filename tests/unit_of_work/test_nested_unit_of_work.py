"""A Unit of Work started inside another active one joins the outer transaction.

The nested Unit of Work shares the outer session. If its commit wrote through that
session, it would persist the outer's pending writes, and its rollback would
discard them. With no savepoints, the nested Unit of Work stays off the context
stack. Writes then resolve to the outermost Unit of Work. Only the outermost one
commits or rolls back the real transaction.
"""

import pytest

from protean import UnitOfWork
from protean.exceptions import TransactionError
from protean.utils.globals import _uow_context_stack

from .elements import Person, PersonRepository


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Person)
    test_domain.register(PersonRepository, part_of=Person)
    test_domain.init(traverse=False)


def _count(test_domain):
    return len(test_domain.repository_for(Person)._dao.query.all().items)


class TestNestedUnitOfWork:
    def test_nested_is_transparent_active_uow_stays_the_outer(self, test_domain):
        with UnitOfWork() as outer:
            with UnitOfWork() as inner:
                assert inner._nested is True
                assert _uow_context_stack.top is outer
            assert outer.in_progress is True

    def test_nested_commit_persists_all(self, test_domain):
        repo = test_domain.repository_for(Person)
        with UnitOfWork():
            repo.add(Person(first_name="A", last_name="X"))
            with UnitOfWork():
                repo.add(Person(first_name="B", last_name="X"))
            repo.add(Person(first_name="C", last_name="X"))
        assert _count(test_domain) == 3

    def test_outer_rollback_after_inner_commit_persists_nothing(self, test_domain):
        repo = test_domain.repository_for(Person)
        with pytest.raises(RuntimeError):
            with UnitOfWork():
                repo.add(Person(first_name="A", last_name="X"))
                with UnitOfWork():
                    repo.add(Person(first_name="B", last_name="X"))
                repo.add(Person(first_name="C", last_name="X"))
                raise RuntimeError("force outer rollback")
        assert _count(test_domain) == 0

    def test_exception_inside_inner_rolls_back_all(self, test_domain):
        repo = test_domain.repository_for(Person)
        with pytest.raises(RuntimeError):
            with UnitOfWork():
                repo.add(Person(first_name="A", last_name="X"))
                with UnitOfWork():
                    repo.add(Person(first_name="B", last_name="X"))
                    raise RuntimeError("boom in inner")
        assert _count(test_domain) == 0

    def test_explicit_inner_rollback_dooms_the_transaction(self, test_domain):
        repo = test_domain.repository_for(Person)
        with pytest.raises(TransactionError, match="rollback-only"):
            with UnitOfWork():
                repo.add(Person(first_name="A", last_name="X"))
                inner = UnitOfWork()
                inner.start()
                repo.add(Person(first_name="B", last_name="X"))
                inner.rollback()
                repo.add(Person(first_name="C", last_name="X"))
        assert _count(test_domain) == 0
        assert _uow_context_stack.top is None

    def test_reused_instance_is_not_stuck_nested(self, test_domain):
        # ``start()`` recomputes nesting. A stale ``_nested`` would turn the reused
        # commit into a no-op that loses the write and leaves the instance on the
        # context stack.
        repo = test_domain.repository_for(Person)
        u = UnitOfWork()
        with UnitOfWork():
            u.start()
            u.commit()

        u.start()
        assert u._nested is False
        repo.add(Person(first_name="KEPT", last_name="X"))
        u.commit()

        assert _uow_context_stack.top is None
        assert _count(test_domain) == 1


class TestOuterCommitOfADoomedTransaction:
    # A transaction is doomed when a nested Unit of Work failed. Its caller caught
    # that failure before the outer block ended.

    def test_outer_commit_of_a_doomed_transaction_raises(self, test_domain):
        repo = test_domain.repository_for(Person)
        err = RuntimeError("boom")
        with pytest.raises(RuntimeError) as excinfo:
            with UnitOfWork():
                repo.add(Person(first_name="A", last_name="X"))
                try:
                    with UnitOfWork():
                        raise err
                except RuntimeError:
                    pass
        assert excinfo.value is err
        assert _count(test_domain) == 0
        assert _uow_context_stack.top is None

    def test_direct_commit_raises_the_cause_and_rolls_back(self, test_domain):
        repo = test_domain.repository_for(Person)
        err = ValueError("inner failure")
        uow = UnitOfWork()
        uow.start()
        repo.add(Person(first_name="A", last_name="X"))
        try:
            with UnitOfWork():
                raise err
        except ValueError:
            pass

        with pytest.raises(ValueError) as excinfo:
            uow.commit()

        assert excinfo.value is err
        assert uow.in_progress is False
        assert _uow_context_stack.top is None
        assert _count(test_domain) == 0

    def test_the_first_nested_failure_is_raised(self, test_domain):
        first = RuntimeError("first")
        with pytest.raises(RuntimeError) as excinfo:
            with UnitOfWork():
                try:
                    with UnitOfWork():
                        raise first
                except RuntimeError:
                    pass
                try:
                    with UnitOfWork():
                        raise KeyError("second")
                except KeyError:
                    pass
        assert excinfo.value is first

    def test_the_cause_is_not_replaced_by_a_second_rollback(self, test_domain):
        # A second rollback in ``__exit__`` would raise InvalidOperationError in
        # place of the cause.
        caught: list[BaseException] = []
        try:
            with UnitOfWork():
                try:
                    with UnitOfWork():
                        raise LookupError("cause")
                except LookupError:
                    pass
        except Exception as exc:
            caught.append(exc)

        assert len(caught) == 1
        assert type(caught[0]) is LookupError
        assert caught[0].args == ("cause",)

    def test_explicit_commit_inside_the_outer_block_raises_the_cause(self, test_domain):
        repo = test_domain.repository_for(Person)
        err = RuntimeError("inner")
        with pytest.raises(RuntimeError) as excinfo:
            with UnitOfWork() as uow:
                repo.add(Person(first_name="A", last_name="X"))
                try:
                    with UnitOfWork():
                        raise err
                except RuntimeError:
                    pass
                uow.commit()

        assert excinfo.value is err
        assert _count(test_domain) == 0
        assert _uow_context_stack.top is None

    def test_a_doomed_instance_commits_normally_when_reused(self, test_domain):
        repo = test_domain.repository_for(Person)
        uow = UnitOfWork()
        with pytest.raises(RuntimeError):
            with uow:
                try:
                    with UnitOfWork():
                        raise RuntimeError("boom")
                except RuntimeError:
                    pass

        with uow:
            repo.add(Person(first_name="KEPT", last_name="X"))

        assert _count(test_domain) == 1
        assert _uow_context_stack.top is None

    def test_the_cause_is_dropped_when_the_outer_block_raises(self, test_domain):
        uow = UnitOfWork()
        with pytest.raises(KeyError):
            with uow:
                try:
                    with UnitOfWork():
                        raise RuntimeError("inner")
                except RuntimeError:
                    pass
                assert isinstance(uow._rollback_cause, RuntimeError)
                raise KeyError("outer")

        assert uow._rollback_cause is None
        assert uow.in_progress is False

    def test_the_cause_is_dropped_by_a_manual_rollback(self, test_domain):
        uow = UnitOfWork()
        uow.start()
        try:
            with UnitOfWork():
                raise RuntimeError("inner")
        except RuntimeError:
            pass
        assert isinstance(uow._rollback_cause, RuntimeError)

        uow.rollback()

        assert uow._rollback_cause is None
        assert uow.in_progress is False

    def test_an_ended_participant_does_not_record_the_cause(self, test_domain):
        later = RuntimeError("later")
        with pytest.raises(RuntimeError) as excinfo:
            with UnitOfWork():
                try:
                    with UnitOfWork() as inner:
                        inner.commit()
                        raise KeyError("after commit")
                except KeyError:
                    pass
                try:
                    with UnitOfWork():
                        raise later
                except RuntimeError:
                    pass
        assert excinfo.value is later
        assert _uow_context_stack.top is None
