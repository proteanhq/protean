import pytest
from hypothesis import find, given
from hypothesis import settings as hypothesis_settings

from protean.exceptions import ExpectedVersionError, ObjectNotFoundError
from tests.shared import POSTGRES_URI, provider_adapter
from tests.verification.differential import (
    Add,
    ConcurrentUpdate,
    Query,
    Read,
    Update,
    _exc_class_tag,
    build_parity_domain,
    diff_observations,
    format_divergences,
    histories,
    parity_settings,
    run_history,
)

pytestmark = pytest.mark.no_test_domain

_EXPECTED_VERSION_ERROR = _exc_class_tag(ExpectedVersionError)
_OBJECT_NOT_FOUND_ERROR = _exc_class_tag(ObjectNotFoundError)

# The module builds each domain, repository and table set once, because a build
# per Hypothesis example would take most of the runtime. ``run_history`` resets
# each provider before it replays, so examples can share them.
_memory_domain, _memory_repo = build_parity_domain({"provider": "memory"})
_sqlite_domain, _sqlite_repo = build_parity_domain(
    {"provider": "sqlite", "database_uri": "sqlite:///:memory:"}
)
_lost_update_domain, _lost_update_repo = build_parity_domain(
    {"provider": "memory"}, bug="lost_update"
)
_dropped_balance_domain, _dropped_balance_repo = build_parity_domain(
    {"provider": "memory"}, bug="dropped_balance"
)


@parity_settings
@given(history=histories())
def test_memory_and_sqlite_agree(history):
    memory = run_history(_memory_domain, _memory_repo, history)
    sqlite = run_history(_sqlite_domain, _sqlite_repo, history)

    divergences = diff_observations(memory, sqlite)
    assert not divergences, format_divergences(history, divergences)


def test_correct_sqlite_pins_expected_exception_classes():
    # The parity test passes when both adapters stop raising
    # ``ExpectedVersionError`` on a stale write or ``ObjectNotFoundError`` on an
    # absent read. These pins fail on that shared regression.
    stale = run_history(
        _sqlite_domain,
        _sqlite_repo,
        [Add("id0", "seed", 0), ConcurrentUpdate("id0", 1, 2)],
    )
    # The last slot of the ``concurrent`` observation is the stale second write.
    assert stale[1][-1] == _EXPECTED_VERSION_ERROR, stale[1]

    missing = run_history(_sqlite_domain, _sqlite_repo, [Read("absent")])
    assert missing[0][-1] == _OBJECT_NOT_FOUND_ERROR, missing[0]


def test_seeded_lost_update_divergence_is_caught_and_shrunk():
    def diverges(history) -> bool:
        sqlite = run_history(_sqlite_domain, _sqlite_repo, history)
        buggy = run_history(_lost_update_domain, _lost_update_repo, history)
        return bool(diff_observations(sqlite, buggy))

    # If the harness caught nothing, ``find`` would raise ``NoSuchExample``.
    minimal = find(histories(), diverges, settings=parity_settings)

    # Only a concurrent update can expose last-write-wins, so the shrunk
    # reproduction contains one. The shrunk length depends on Hypothesis' shrinker
    # and varies by profile, such as CI's ``derandomize``, so the test leaves it
    # unchecked.
    assert any(isinstance(op, ConcurrentUpdate) for op in minimal), minimal
    # With every concurrent update removed, the two adapters agree again, so the
    # race causes the divergence.
    without_race = [op for op in minimal if not isinstance(op, ConcurrentUpdate)]
    assert not diverges(without_race), without_race


def test_seeded_lost_update_is_not_vacuous_on_a_fixed_history():
    # If the two adapters ever agree here, the seed plants no divergence, and the
    # shrinking test above passes without testing anything.
    history = [Add("id0", "seed", 0), ConcurrentUpdate("id0", 1, 2)]

    sqlite = run_history(_sqlite_domain, _sqlite_repo, history)
    buggy = run_history(_lost_update_domain, _lost_update_repo, history)

    divergences = diff_observations(sqlite, buggy)
    # Position 1 is the concurrent update, where the OCC divergence shows.
    concurrent = next(d for d in divergences if d[0] == 1)
    sqlite_obs, buggy_obs = concurrent[1], concurrent[2]
    assert sqlite_obs[-1] == _EXPECTED_VERSION_ERROR, sqlite_obs
    assert buggy_obs[-1] != _EXPECTED_VERSION_ERROR, buggy_obs


def test_seeded_dropped_balance_divergence_is_caught_on_read_query_and_snapshot():
    # The lost-update seed covers only the concurrency and exception channel. This
    # seed zeroes the balance on write. It covers the read, query and snapshot
    # channels.
    history = [Add("id0", "seed", 5), Read("id0"), Query(3)]

    sqlite = run_history(_sqlite_domain, _sqlite_repo, history)
    corrupt = run_history(_dropped_balance_domain, _dropped_balance_repo, history)

    divergences = diff_observations(sqlite, corrupt)
    # A step observation is ``(index, kind, ...)``. The final snapshot is
    # ``("final", ...)``. Splitting on the marker keeps snapshots out of the kinds.
    diverged_ops = {left[1] for _, left, _ in divergences if left[0] != "final"}
    final_diverged = any(left[0] == "final" for _, left, _ in divergences)

    # The read and the snapshot show balance 5 against 0. ``Query(3)`` matches id0
    # only on the correct side.
    assert "read" in diverged_ops, divergences
    assert "query" in diverged_ops, divergences
    assert final_diverged, divergences


def test_diff_observations_reports_positions_and_length_mismatch():
    assert diff_observations([("a", 1)], [("a", 1)]) == []

    position = diff_observations([("a", 1)], [("a", 2)])
    assert position == [(0, ("a", 1), ("a", 2))]

    length = diff_observations([("a", 1), ("b", 2)], [("a", 1)])
    assert ("length", 2, 1) in length


def test_run_history_records_an_unexpected_raise_as_an_observation():
    """An update to an absent id stands in for an operation the generator never emits."""
    observations = run_history(_sqlite_domain, _sqlite_repo, [Update("ghost", 5)])

    assert observations[0] == (0, "raised", _OBJECT_NOT_FOUND_ERROR), observations


# PostgreSQL is a real MVCC backend, so this leg checks parity against real
# concurrency control. It runs outside the process, so the FULL leg runs fewer
# examples than the in-process SQLite comparison to keep its runtime down.
pg_parity_settings = hypothesis_settings(parity_settings, max_examples=40)


@pytest.fixture(scope="module")
def postgresql_parity():
    """Yield a PostgreSQL domain and repository to pair with the module-level Memory one."""
    pg_domain, pg_repo = build_parity_domain(
        {"provider": "postgresql", "database_uri": POSTGRES_URI}
    )
    provider = provider_adapter(pg_domain, "default")
    try:
        yield pg_domain, pg_repo
    finally:
        try:
            with pg_domain.domain_context():
                provider.drop_schema()
        finally:
            provider.close()


@pytest.mark.postgresql
def test_memory_and_postgresql_agree(postgresql_parity):
    pg_domain, pg_repo = postgresql_parity

    @pg_parity_settings
    @given(history=histories())
    def _property(history):
        memory = run_history(_memory_domain, _memory_repo, history)
        postgresql = run_history(pg_domain, pg_repo, history)

        divergences = diff_observations(memory, postgresql)
        assert not divergences, format_divergences(history, divergences)

    _property()
