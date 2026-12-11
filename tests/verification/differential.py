"""Replay one randomized repository history on two adapters and diff the outcomes.

The property suite checks randomized histories against one adapter. The
cross-adapter conformance suite runs fixed tests against every adapter. Neither
replays one randomized history on two adapters, so an adapter-specific
divergence can pass both suites. One example is two adapters that behave
differently under a stale-version write. A single-adapter test cannot see that
divergence.

:func:`histories` generates operations over a small pool of aggregates: ``add``,
``update``, sequential concurrent-update, ``read``, filtered ``query`` and
``delete``. :func:`run_history` replays the history on one adapter. It records
the final aggregate state, ``_version``, query result sets and the class of any
raised exception. :func:`diff_observations` compares the two observation lists.
Hypothesis shrinks any divergence to a minimal reproduction.

The harness covers Memory and SQL, the adapters of the ``transactional``
conformance tier. The harness leaves out the Event Store. ``F()`` and optimistic
concurrency control (OCC) semantics differ there by design, as the conformance
tiering records. The core suite compares Memory with SQLite. The FULL leg
compares Memory with PostgreSQL.

The harness misses a bug that both adapters share. The seeded-divergence tests
plant two bugs and check that the harness catches a divergence on each
observation channel. ``lost_update`` covers the concurrency and exception
channel. ``dropped_balance`` covers the read, query and final-state channels.

Observations are plain tuples of primitives, so a divergence prints as a readable
shrunk counterexample.
"""

from __future__ import annotations

import typing
from dataclasses import dataclass

from hypothesis import settings
from hypothesis import strategies as st

from protean.adapters.database.memory import DictDAO, MemoryDatabase
from protean.core.aggregate import BaseAggregate
from protean.core.repository import BaseRepository
from protean.domain import Domain
from protean.fields import Integer, String
from tests.shared import provider_adapter
from tests.verification.strategies import _names, property_settings

# Only ``==`` (the diff) and ``repr`` (the shrunk Hypothesis counterexample) read
# these tuples. A dataclass would print a longer counterexample.
Observation = tuple
Divergence = tuple

# ``property_settings`` turns the deadline off and suppresses ``too_slow``. Each
# example replays the whole history on two adapters, so the run takes fewer
# examples than a single-adapter property.
parity_settings = settings(property_settings, max_examples=150)

_balances = st.integers(min_value=-50, max_value=50)


def _exc_class_tag(cls: type[BaseException]) -> str:
    """Return a tag for an exception class from its fully qualified name.

    The tag includes the module, so two same-named exceptions from different
    packages, such as ``IntegrityError``, never read as agreement. Tests derive
    their expected tags through this function, so a pin always matches what
    :func:`_exc_tag` records.
    """
    return f"err:{cls.__module__}.{cls.__qualname__}"


def _exc_tag(exc: Exception) -> str:
    """Return the tag of the exception's fully qualified class.

    The tag leaves out the message, which carries adapter-specific text and would
    report false divergences.
    """
    return _exc_class_tag(type(exc))


def make_account_cls() -> type[BaseAggregate]:
    """Return a fresh ``Account`` aggregate class.

    Each domain gets its own class, so registering the concept in two live domains
    cannot cross-bind element metadata.
    """

    class Account(BaseAggregate):
        # 50 matches the ``max_size`` of the ``_names`` strategy.
        name = String(max_length=50)
        balance = Integer(default=0)

    return Account


def build_parity_domain(
    provider_config: dict[str, typing.Any],
    *,
    bug: typing.Literal["lost_update", "dropped_balance"] | None = None,
) -> tuple[Domain, BaseRepository]:
    """Build a domain with one ``Account`` aggregate on one provider.

    Returns the domain and its materialized repository. The repository is built
    once here because ``clear`` empties the provider and leaves the repository in
    place.

    ``bug`` swaps in a broken Memory DAO, which the seeded-divergence tests use to
    plant a Memory-vs-SQL divergence. ``"lost_update"`` skips the OCC version
    check. ``"dropped_balance"`` zeroes the balance on every write.
    """
    domain = Domain(
        name="Differential",
        config={
            "identity_type": "string",
            "databases": {"default": provider_config},
        },
    )
    account_cls = make_account_cls()
    domain.register(account_cls)
    domain.init(traverse=False)

    if bug is not None:
        _install_memory_bug(provider_adapter(domain, "default"), bug)

    with domain.domain_context():
        repo = domain.repository_for(account_cls)
        # Materialize the model before creating tables.
        _ = repo._dao
        provider_adapter(domain, "default").create_schema()

    return domain, repo


class _LastWriteWinsDAO(DictDAO):
    """A Memory DAO that ignores the expected version on update.

    Forcing ``expected_version=None`` skips the snapshot version check and the
    ``record_version_check`` call, so the compare-and-set in
    ``MemorySession.commit`` has nothing to reconcile. A stale write wins without
    raising ``ExpectedVersionError``. The DAO reproduces the lost update that OCC
    prevents. It diverges on the concurrency and exception channel.
    """

    def update(
        self,
        session: typing.Any,
        model: typing.Any,
        *,
        expected_version: int | None = None,
    ) -> typing.Any:
        return super().update(session, model, expected_version=None)


class _DroppedBalanceDAO(DictDAO):
    """A Memory DAO that stores a balance of ``0`` on every write.

    It corrupts data independently of the version check. A read, a filtered
    query and the final-state snapshot all diverge from a correct adapter. The
    seeded-divergence test uses it to prove that those channels catch a
    divergence.
    """

    def insert(self, session: typing.Any, model: typing.Any) -> typing.Any:
        model["balance"] = 0
        return super().insert(session, model)

    def update(
        self,
        session: typing.Any,
        model: typing.Any,
        *,
        expected_version: int | None = None,
    ) -> typing.Any:
        model["balance"] = 0
        return super().update(session, model, expected_version=expected_version)


_MEMORY_BUGS: dict[str, type[DictDAO]] = {
    "lost_update": _LastWriteWinsDAO,
    "dropped_balance": _DroppedBalanceDAO,
}


def _install_memory_bug(provider: MemoryDatabase, bug: str) -> None:
    """Make a Memory provider instance return a broken DAO.

    It replaces ``dao_for`` on the instance before any repository builds its DAO.
    Every ``Account`` DAO of the domain is then the broken one.
    """
    dao_cls = _MEMORY_BUGS[bug]

    def dao_for(
        entity_cls: type[typing.Any], database_model_cls: type[typing.Any]
    ) -> DictDAO:
        return dao_cls(provider, entity_cls, database_model_cls)

    provider.dao_for = dao_for  # type: ignore[method-assign]


# Each operation holds every input it needs (ids, field values). The two
# adapters then replay byte-identical operations.


@dataclass(frozen=True)
class Add:
    id: str
    name: str
    balance: int

    def apply(self, repo: BaseRepository) -> Observation:
        account_cls = repo.meta_.part_of
        agg = account_cls(id=self.id, name=self.name, balance=self.balance)
        repo.add(agg)
        return ("add", self.id, agg._version)


@dataclass(frozen=True)
class Update:
    id: str
    balance: int

    def apply(self, repo: BaseRepository) -> Observation:
        # ``histories`` draws this id from the live ids, so the save succeeds.
        agg = repo.get(self.id)
        agg.balance = self.balance
        repo.add(agg)
        return ("update", self.id, agg._version)


@dataclass(frozen=True)
class ConcurrentUpdate:
    """Two writers load the same aggregate at one version and both try to save.

    It runs the lost-update race in sequence. The first save
    advances the version while the second still expects the old one. An
    OCC-correct adapter raises ``ExpectedVersionError`` on the second save, and a
    lost-update adapter accepts it. ``apply`` records the outcome either way.
    """

    id: str
    balance_a: int
    balance_b: int

    def apply(self, repo: BaseRepository) -> Observation:
        first_writer = repo.get(self.id)
        second_writer = repo.get(self.id)

        first_writer.balance = self.balance_a
        repo.add(first_writer)
        first = first_writer._version

        try:
            second_writer.balance = self.balance_b
            repo.add(second_writer)
            second: typing.Any = second_writer._version
        except Exception as exc:
            second = _exc_tag(exc)
        return ("concurrent", self.id, first, second)


@dataclass(frozen=True)
class Read:
    id: str

    def apply(self, repo: BaseRepository) -> Observation:
        try:
            agg = repo.get(self.id)
            return ("read", self.id, agg.name, agg.balance, agg._version)
        except Exception as exc:
            return ("read", self.id, _exc_tag(exc))


@dataclass(frozen=True)
class Delete:
    id: str

    def apply(self, repo: BaseRepository) -> Observation:
        # The generator only deletes a live id, so the load always finds it.
        agg = repo.get(self.id)
        # A hard delete through the DAO is the sanctioned escape hatch, because the
        # repository has no public alias for it.
        repo._dao.delete(agg)
        return ("delete", self.id, "ok")


@dataclass(frozen=True)
class Query:
    """A filtered read of the aggregates with ``balance >= threshold``.

    The result is a sorted list of ``(id, balance)``, so the comparison covers the
    set of matched rows. No adapter guarantees row order without ``order_by``, as
    ``docs/reference/guarantees.md`` states, and this query passes none.
    """

    threshold: int

    def apply(self, repo: BaseRepository) -> Observation:
        result = repo.query.filter(balance__gte=self.threshold).all()
        rows = sorted((item.id, item.balance) for item in result.items)
        return ("query", self.threshold, tuple(rows))


Operation = Add | Update | ConcurrentUpdate | Read | Delete | Query


@st.composite
def histories(draw: st.DrawFn) -> list[Operation]:
    """Draw a randomized history over a small pool of aggregates.

    The strategy tracks the live ids while it draws. ``update``, ``concurrent``
    and ``delete`` target an existing aggregate. ``add`` targets a fresh id. A
    correct Memory adapter and a correct SQL adapter therefore agree on every
    step. The strategy never reuses a deleted id. No step then depends on how an
    adapter treats an add over a deleted row.
    """
    operations: list[Operation] = []
    live: list[str] = []
    next_id = 0

    for _ in range(draw(st.integers(min_value=1, max_value=12))):
        kinds = ["add", "query", "read"]
        if live:
            kinds += ["update", "concurrent", "delete", "read_live"]
        kind = draw(st.sampled_from(kinds))

        if kind == "add":
            new_id = f"id{next_id}"
            next_id += 1
            operations.append(Add(new_id, draw(_names), draw(_balances)))
            live.append(new_id)
        elif kind == "update":
            operations.append(Update(draw(st.sampled_from(live)), draw(_balances)))
        elif kind == "concurrent":
            operations.append(
                ConcurrentUpdate(
                    draw(st.sampled_from(live)), draw(_balances), draw(_balances)
                )
            )
        elif kind == "delete":
            target = draw(st.sampled_from(live))
            live.remove(target)
            operations.append(Delete(target))
        elif kind == "read_live":
            operations.append(Read(draw(st.sampled_from(live))))
        elif kind == "read":
            # The id may be fresh, live or deleted, so this read can miss.
            # ``read_live`` reads an id that exists.
            operations.append(Read(f"id{draw(st.integers(0, next_id))}"))
        else:
            operations.append(Query(draw(_balances)))

    return operations


def run_history(
    domain: Domain, repo: BaseRepository, history: list[Operation]
) -> list[Observation]:
    """Replay ``history`` against one adapter and return the outcome of each step.

    The provider is cleared first, so each replay starts from an empty store. The
    final snapshot holds the id, name, balance and version of every surviving
    aggregate. The diff then reports a divergence in end state that no single step
    shows.

    The function records an unexpected raise as a ``("raised", <class>)``
    observation. If only one adapter raises, the diff reports the raise as a
    divergence. The test therefore reaches the diff when either adapter raises an
    ``Exception``.
    """
    observations: list[Observation] = []
    with domain.domain_context():
        domain.databases["default"].clear()
        for index, operation in enumerate(history):
            try:
                observations.append((index, *operation.apply(repo)))
            except Exception as exc:
                observations.append((index, "raised", _exc_tag(exc)))

        final = repo.query.all()
        snapshot = sorted(
            (item.id, item.name, item.balance, item._version) for item in final.items
        )
        observations.append(("final", tuple(snapshot)))
    return observations


def diff_observations(
    left: list[Observation], right: list[Observation]
) -> list[Divergence]:
    """Return the positions where two observation lists disagree.

    Each entry is ``(position, left_obs, right_obs)``. An empty list means the two
    adapters produced identical observable behavior for the history.
    """
    divergences: list[Divergence] = []
    # With ``strict=False``, ``zip`` stops at the shorter list without raising. The
    # length check below reports an early abort on one adapter as a divergence.
    for position, (left_obs, right_obs) in enumerate(zip(left, right, strict=False)):
        if left_obs != right_obs:
            divergences.append((position, left_obs, right_obs))
    if len(left) != len(right):
        divergences.append(("length", len(left), len(right)))
    return divergences


def format_divergences(history: list[Operation], divergences: list[Divergence]) -> str:
    """Return the assertion message for a failing parity example."""
    lines = ["adapters diverged on history:"]
    lines += [f"  {operation}" for operation in history]
    lines.append("divergences (position, left, right):")
    lines += [f"  {divergence}" for divergence in divergences]
    return "\n".join(lines)
