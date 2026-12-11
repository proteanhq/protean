"""Two processes save aggregates through domains that share one SQLite file.

With the default provider settings, every write commits or fails on a version
check, and none fails with ``database is locked``.
"""

import multiprocessing
import queue
import sys
import traceback
from pathlib import Path
from typing import Any

import pytest

from protean import Domain
from protean.core.aggregate import BaseAggregate
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ExpectedVersionError
from protean.fields import Integer
from tests.shared import provider_adapter

UNITS_PER_PROCESS = 200
WRITERS = ("left", "right")


class Tally(BaseAggregate):
    count = Integer(default=0)


def build_domain(tmp_path: Path, **settings: Any) -> Domain:
    domain = Domain(name="SQLiteTwoWriters")
    domain.config["databases"]["default"] = {
        "provider": "sqlite",
        "database_uri": f"sqlite:///{tmp_path / 'shared.db'}",
        **settings,
    }
    domain.register(Tally)
    domain.init(traverse=False)
    return domain


def seed(tmp_path: Path, identifiers: list[str], **settings: Any) -> Domain:
    """Create the table in the shared file and add a zero ``Tally`` per identifier."""
    domain = build_domain(tmp_path, **settings)
    with domain.domain_context():
        domain.repository_for(Tally)._dao
        provider = provider_adapter(domain)
        provider._metadata.create_all(provider._engine)
        for identifier in identifiers:
            domain.repository_for(Tally).add(Tally(id=identifier))
    return domain


def run_writers(tmp_path: Path, target: Any, identifiers: list[str]) -> list[Any]:
    """Run ``target`` in two spawned processes and return what each reported.

    A child puts one ``(kind, payload)`` pair on ``reports``: ``("result", ...)``
    or ``("error", traceback)``. The test fails on a traceback or a hung child.
    """
    context = multiprocessing.get_context("spawn")
    reports = context.Queue()
    start = context.Barrier(2)
    processes = [
        context.Process(target=target, args=(tmp_path, identifier, reports, start))
        for identifier in identifiers
    ]
    for process in processes:
        process.start()
    # The reports are read before ``join``: a child cannot exit while its
    # report is larger than the pipe buffer and still unread.
    collected = []
    try:
        while len(collected) < len(processes):
            collected.append(reports.get(timeout=120))
    except queue.Empty:
        pass
    for process in processes:
        process.join(timeout=30)
    alive = [process for process in processes if process.is_alive()]
    for process in alive:
        process.kill()

    assert [payload for kind, payload in collected if kind == "error"] == []
    assert alive == []
    return [payload for kind, payload in collected if kind == "result"]


def increment(tmp_path: Path, identifier: str, reports: Any, start: Any) -> None:
    """Load, increment and save one ``Tally`` in ``UNITS_PER_PROCESS`` Units of Work.

    An ``ExpectedVersionError`` counts as a conflict. The child reports
    ``(successes, conflicts)``.
    """
    try:
        domain = build_domain(tmp_path)
        with domain.domain_context():
            repo = domain.repository_for(Tally)
            successes = conflicts = 0
            for unit in range(UNITS_PER_PROCESS):
                try:
                    with UnitOfWork():
                        tally = repo.get(identifier)
                        if unit == 0:
                            # Both writers load before either saves, so two
                            # writers on one aggregate conflict at least once
                            # and the writes overlap from the first unit.
                            start.wait(timeout=60)
                        tally.count += 1
                        repo.add(tally)
                except ExpectedVersionError:
                    conflicts += 1
                else:
                    successes += 1
            reports.put(("result", (successes, conflicts)))
            provider_adapter(domain).close()
    except BaseException:  # sent to the parent, which fails the test
        reports.put(("error", traceback.format_exc()))


@pytest.mark.sqlite
@pytest.mark.no_test_domain
def test_two_processes_commit_every_unit_on_their_own_aggregates(tmp_path):
    domain = seed(tmp_path, list(WRITERS))

    results = run_writers(tmp_path, increment, list(WRITERS))

    assert results == [(UNITS_PER_PROCESS, 0)] * 2
    with domain.domain_context():
        counts = {
            identifier: domain.repository_for(Tally).get(identifier).count
            for identifier in WRITERS
        }
        provider_adapter(domain).close()
    assert counts == dict.fromkeys(WRITERS, UNITS_PER_PROCESS)


@pytest.mark.sqlite
@pytest.mark.no_test_domain
def test_two_processes_on_one_aggregate_fail_only_on_version(tmp_path):
    domain = seed(tmp_path, ["shared"])

    results = run_writers(tmp_path, increment, ["shared", "shared"])

    assert len(results) == 2
    for successes, conflicts in results:
        assert successes + conflicts == UNITS_PER_PROCESS
    # A conflict shows the two writers overlapped on the file.
    assert sum(conflicts for _, conflicts in results) > 0
    with domain.domain_context():
        count = domain.repository_for(Tally).get("shared").count
        provider_adapter(domain).close()
    assert count == sum(successes for successes, _ in results)


@pytest.mark.sqlite
@pytest.mark.no_test_domain
@pytest.mark.skipif(
    sys.version_info < (3, 12), reason="sqlite3 takes `autocommit` from 3.12"
)
def test_provider_accepts_autocommit_false_in_one_process(tmp_path):
    domain = seed(tmp_path, ["solo"], connect_args={"autocommit": False})

    with domain.domain_context():
        repo = domain.repository_for(Tally)
        with UnitOfWork():
            tally = repo.get("solo")
            tally.count += 1
            repo.add(tally)
        count = repo.get("solo").count
        connection = provider_adapter(domain)._engine.raw_connection()
        autocommit = connection.driver_connection.autocommit
        connection.close()
        provider_adapter(domain).close()
    assert autocommit is False
    assert count == 1
