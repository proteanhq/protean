import asyncio
import threading

import pytest

from protean.utils.processing import Priority, current_priority, processing_priority


def test_priority_enum_values():
    assert Priority.BULK == -100
    assert Priority.LOW == -50
    assert Priority.NORMAL == 0
    assert Priority.HIGH == 50
    assert Priority.CRITICAL == 100


def test_priority_enum_ordering():
    assert Priority.BULK < Priority.LOW
    assert Priority.LOW < Priority.NORMAL
    assert Priority.NORMAL < Priority.HIGH
    assert Priority.HIGH < Priority.CRITICAL


def test_priority_enum_is_int():
    assert isinstance(Priority.HIGH, int)
    assert isinstance(Priority.BULK, int)
    assert isinstance(Priority.NORMAL, int)


def test_current_priority_default():
    assert current_priority() == Priority.NORMAL
    assert current_priority() == 0


def test_processing_priority_context_manager():
    assert current_priority() == Priority.NORMAL

    with processing_priority(Priority.HIGH):
        assert current_priority() == Priority.HIGH

    assert current_priority() == Priority.NORMAL


def test_processing_priority_nested_contexts():
    assert current_priority() == Priority.NORMAL

    with processing_priority(Priority.LOW):
        assert current_priority() == Priority.LOW

        with processing_priority(Priority.CRITICAL):
            assert current_priority() == Priority.CRITICAL

        assert current_priority() == Priority.LOW

    assert current_priority() == Priority.NORMAL


def test_processing_priority_with_raw_int():
    with processing_priority(42):
        assert current_priority() == 42

    assert current_priority() == Priority.NORMAL


def test_processing_priority_restores_on_exception():
    assert current_priority() == Priority.NORMAL

    with pytest.raises(RuntimeError, match="boom"):
        with processing_priority(Priority.CRITICAL):
            assert current_priority() == Priority.CRITICAL
            raise RuntimeError("boom")

    assert current_priority() == Priority.NORMAL


def test_current_priority_thread_isolation():
    barrier = threading.Barrier(2)
    results: dict[str, list[int]] = {"thread_a": [], "thread_b": []}

    def thread_a():
        with processing_priority(Priority.HIGH):
            results["thread_a"].append(current_priority())
            # Both threads read their priority while the other's context is active.
            barrier.wait(timeout=5)
            results["thread_a"].append(current_priority())

    def thread_b():
        with processing_priority(Priority.BULK):
            results["thread_b"].append(current_priority())
            barrier.wait(timeout=5)
            results["thread_b"].append(current_priority())

    t_a = threading.Thread(target=thread_a)
    t_b = threading.Thread(target=thread_b)
    t_a.start()
    t_b.start()
    t_a.join(timeout=10)
    t_b.join(timeout=10)

    assert results["thread_a"] == [Priority.HIGH, Priority.HIGH]
    assert results["thread_b"] == [Priority.BULK, Priority.BULK]


@pytest.mark.asyncio
async def test_current_priority_asyncio_isolation():
    results: dict[str, list[int]] = {"task_a": [], "task_b": []}
    sync_event_a = asyncio.Event()
    sync_event_b = asyncio.Event()

    async def task_a():
        with processing_priority(Priority.HIGH):
            results["task_a"].append(current_priority())
            # Each task reads its priority again only after the other has set its own.
            sync_event_a.set()
            await sync_event_b.wait()
            results["task_a"].append(current_priority())

    async def task_b():
        with processing_priority(Priority.BULK):
            results["task_b"].append(current_priority())
            sync_event_b.set()
            await sync_event_a.wait()
            results["task_b"].append(current_priority())

    await asyncio.gather(task_a(), task_b())

    assert results["task_a"] == [Priority.HIGH, Priority.HIGH]
    assert results["task_b"] == [Priority.BULK, Priority.BULK]


@pytest.mark.asyncio
async def test_processing_priority_with_async_code():
    async def inner_coroutine() -> int:
        # ``sleep(0)`` returns control to the event loop, as an I/O call would.
        await asyncio.sleep(0)
        return current_priority()

    async def middle_coroutine() -> int:
        return await inner_coroutine()

    result = await middle_coroutine()
    assert result == Priority.NORMAL

    with processing_priority(Priority.CRITICAL):
        result = await middle_coroutine()
        assert result == Priority.CRITICAL

    result = await middle_coroutine()
    assert result == Priority.NORMAL


def test_processing_priority_normal_is_noop():
    assert current_priority() == Priority.NORMAL

    with processing_priority(Priority.NORMAL):
        assert current_priority() == Priority.NORMAL

    assert current_priority() == Priority.NORMAL


def test_processing_priority_zero_is_same_as_normal():
    with processing_priority(0):
        assert current_priority() == 0
        assert current_priority() == Priority.NORMAL

    assert current_priority() == Priority.NORMAL


def test_priority_members_cover_expected_names():
    expected = {"BULK", "LOW", "NORMAL", "HIGH", "CRITICAL"}
    actual = {member.name for member in Priority}
    assert actual == expected
