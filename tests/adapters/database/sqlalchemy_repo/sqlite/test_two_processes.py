"""Two processes save aggregates through domains that share one SQLite file.

With the default provider settings, the second writer waits for the first
writer's commit instead of failing with ``database is locked``.
"""

import multiprocessing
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


def build_domain(tmp_path: Path) -> Domain:
    domain = Domain(name="SQLiteTwoWriters")
    domain.config["databases"]["default"] = {
        "provider": "sqlite",
        "database_uri": f"sqlite:///{tmp_path / 'shared.db'}",
    }
    domain.register(Tally)
    domain.init(traverse=False)
    return domain


def seed(tmp_path: Path, identifiers: list[str]) -> Domain:
    """Create the table in the shared file and add a zero ``Tally`` per identifier."""
    domain = build_domain(tmp_path)
    with domain.domain_context():
        domain.repository_for(Tally)._dao
        provider = provider_adapter(domain)
        provider._metadata.create_all(provider._engine)
        for identifier in identifiers:
            domain.repository_for(Tally).add(Tally(id=identifier))
    return domain


def run_writers(tmp_path: Path, target: Any, identifiers: list[str]) -> list[Any]:
    """Run ``target`` in two spawned processes and return what each reported.

    A child puts a traceback on ``errors`` for any unexpected exception and its
    result on ``results``. The test fails on a traceback or a hung child.
    """
    context = multiprocessing.get_context("spawn")
    errors = context.Queue()
    results = context.Queue()
    start = context.Barrier(2)
    processes = [
        context.Process(
            target=target,
            args=(tmp_path, identifier, errors, results, start),
        )
        for identifier in identifiers
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=120)
    alive = [process for process in processes if process.is_alive()]
    for process in alive:
        process.kill()

    assert alive == []
    reported = []
    while not errors.empty():
        reported.append(errors.get())
    assert reported == []

    collected = []
    while not results.empty():
        collected.append(results.get())
    return collected


def increment(
    tmp_path: Path, identifier: str, errors: Any, results: Any, start: Any
) -> None:
    """Load, increment and save one ``Tally`` in ``UNITS_PER_PROCESS`` Units of Work.

    An ``ExpectedVersionError`` counts as a conflict. The child puts
    ``(successes, conflicts)`` on ``results``.
    """
    try:
        domain = build_domain(tmp_path)
        with domain.domain_context():
            repo = domain.repository_for(Tally)
            # The domain is built in each process first, so both start to
            # write together.
            start.wait(timeout=60)
            successes = conflicts = 0
            for _ in range(UNITS_PER_PROCESS):
                try:
                    with UnitOfWork():
                        tally = repo.get(identifier)
                        tally.count += 1
                        repo.add(tally)
                except ExpectedVersionError:
                    conflicts += 1
                else:
                    successes += 1
            results.put((successes, conflicts))
            provider_adapter(domain).close()
    except BaseException:  # sent to the parent, which fails the test
        errors.put(traceback.format_exc())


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
    with domain.domain_context():
        count = domain.repository_for(Tally).get("shared").count
        provider_adapter(domain).close()
    assert count == sum(successes for successes, _ in results)
