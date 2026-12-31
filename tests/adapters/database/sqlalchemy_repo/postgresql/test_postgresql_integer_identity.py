"""psycopg 3 binds a Python ``str`` as text, and PostgreSQL has no ``integer = text`` operator.

A ``FieldSpec`` of ``str`` holds the identity as a string, and an ``int`` field
holds an integer. These tests cover both for an integer identity.
"""

import itertools

import pytest

from protean import Aggregate
from protean.domain import Domain
from protean.fields import FieldSpec, auto, field
from protean.utils.query import Q
from protean.utils.reflection import id_field
from tests.shared import POSTGRES_URI, provider_adapter

_counter = itertools.count(1)


def next_int() -> int:
    return next(_counter)


class Counted(Aggregate):
    title: str | None = field(max_length=50, default=None)


class DeclaredAuto(Aggregate):
    ticket_id: int = auto(identifier=True)
    title: str | None = field(max_length=50, default=None)


class FieldFunction(Aggregate):
    ticket_id: int = field(identifier=True, default_factory=next_int)
    title: str | None = field(max_length=50, default=None)


class IdentifierDefault(Aggregate):
    ticket_id = FieldSpec(str, field_kind="identifier", identifier=True, default="7")
    title: str | None = field(max_length=50, default=None)


class CallerFilled(Aggregate):
    code: str = field(identifier=True, max_length=20)
    title: str | None = field(max_length=50, default=None)


def postgres_domain(aggregate_cls, **config) -> Domain:
    identity_function = (
        next_int if config.get("identity_strategy") == "function" else None
    )
    domain = Domain(
        name="PostgresIntegerIdentity",
        config={
            "identity_type": "integer",
            "databases": {
                "default": {"provider": "postgresql", "database_uri": POSTGRES_URI}
            },
            **config,
        },
        identity_function=identity_function,
    )
    domain.register(aggregate_cls)
    domain.init(traverse=False)
    return domain


@pytest.mark.postgresql
@pytest.mark.parametrize(
    ("aggregate_cls", "config", "values", "column_type"),
    [
        (Counted, {"identity_strategy": "function"}, {}, "INTEGER"),
        (DeclaredAuto, {"identity_strategy": "function"}, {}, "INTEGER"),
        (FieldFunction, {}, {}, "INTEGER"),
        (IdentifierDefault, {}, {}, "INTEGER"),
        # A ``str`` identifier takes a column of its own type.
        (CallerFilled, {}, {"code": "42"}, "VARCHAR(20)"),
    ],
)
def test_an_integer_identity_saves_and_loads_back(
    aggregate_cls, config, values, column_type
):
    domain = postgres_domain(aggregate_cls, **config)
    try:
        with domain.domain_context():
            repo = domain.repository_for(aggregate_cls)
            provider = provider_adapter(domain, "default")
            table = repo._dao.database_model_cls.__table__
            id_name = id_field(aggregate_cls).field_name
            compiled = table.columns[id_name].type.compile(
                dialect=provider._engine.dialect
            )
            assert compiled == column_type

            provider._metadata.create_all(provider._engine)
            try:
                saved = aggregate_cls(title="first", **values)
                repo.add(saved)
                loaded = repo.get(getattr(saved, id_name))
            finally:
                provider._metadata.drop_all(provider._engine)

        assert getattr(loaded, id_name) == getattr(saved, id_name)
        assert loaded.title == "first"
    finally:
        domain.close()


class TiedJob(Aggregate):
    job_id = FieldSpec(str, field_kind="auto", identifier=True)
    status: str = field(max_length=20, default="ready")
    seq: int


@pytest.mark.postgresql
def test_a_claim_breaks_order_ties_by_the_integer_id_value():
    # The field holds the id as a ``str``, and "10" sorts before "2", so the
    # claim must order its rows by the column's integer values.
    ids = iter([10, 2])
    domain = Domain(
        name="PostgresIntegerIdentityClaim",
        config={
            "identity_type": "integer",
            "identity_strategy": "function",
            "databases": {
                "default": {"provider": "postgresql", "database_uri": POSTGRES_URI}
            },
        },
        identity_function=lambda: next(ids),
    )
    try:
        domain.register(TiedJob)
        domain.init(traverse=False)
        with domain.domain_context():
            repo = domain.repository_for(TiedJob)
            # Reading the DAO registers the table in the provider's metadata.
            dao = repo._dao
            provider = provider_adapter(domain, "default")
            provider._metadata.create_all(provider._engine)
            try:
                repo.add(TiedJob(seq=0))
                repo.add(TiedJob(seq=0))
                claimed = dao.claim(
                    Q(status="ready"),
                    {"status": "claimed"},
                    limit=10,
                    order_by=["seq", "job_id"],
                )
            finally:
                provider._metadata.drop_all(provider._engine)

        assert [job.job_id for job in claimed] == ["2", "10"]
    finally:
        domain.close()
