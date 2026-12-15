"""Element lookups on a free-form list, such as ``List()`` or ``list[Any]``.

A free-form list holds items of any type, so ``any``, ``overlap`` and
``contains`` raise ``NotImplementedError`` on every adapter. A list that
declares its item type keeps these lookups.
"""

import typing
from typing import Any

import pytest

from protean import Aggregate, ValueObject
from protean.domain import Domain
from protean.fields import List, String
from protean.fields import ValueObject as ValueObjectField
from protean.utils.query import Q
from tests.shared import ELASTICSEARCH_URI, POSTGRES_URI

pytestmark = pytest.mark.no_test_domain


class Ledger(Aggregate):
    name: String(max_length=50)
    history: List()
    rows: list[dict[str, Any]] | None = None
    tags: list[str] | None = None


class Archive(Aggregate):
    name: String(max_length=50)
    entries: List(referenced_as="entry_list")


class Variants(Aggregate):
    typing_list: typing.List | None = None  # noqa: UP006 (the spelling under test)
    optional_items: list[Any | None] | None = None
    object_list: list[object] | None = None
    list_or_dict: list[Any] | dict[str, Any] | None = None


class Labels(ValueObject):
    tags: List()


class Shelf(Aggregate):
    name: String(max_length=50)
    labels = ValueObjectField(Labels)


def _database_config(provider: str, tmp_path: Any) -> dict[str, Any]:
    if provider == "memory":
        return {"provider": "memory"}
    if provider == "sqlite":
        return {"provider": "sqlite", "database_uri": f"sqlite:///{tmp_path}/t.db"}
    if provider == "postgresql":
        return {"provider": "postgresql", "database_uri": POSTGRES_URI}
    return {
        "provider": "elasticsearch",
        "database": "elasticsearch",
        "database_uri": ELASTICSEARCH_URI,
    }


@pytest.fixture
def domain(request, tmp_path):
    domain = Domain(
        name="FreeFormListLookups",
        config={"databases": {"default": _database_config(request.param, tmp_path)}},
    )
    try:
        domain.register(Ledger)
        domain.register(Archive)
        domain.register(Labels)
        domain.register(Shelf)
        if request.param == "memory":
            domain.register(Variants)
        domain.init(traverse=False)

        with domain.domain_context():
            domain.setup_database()
            try:
                yield domain
            finally:
                domain.drop_database()
                domain.databases.close()
    finally:
        domain.close()


ALL_PROVIDERS = [
    "memory",
    "sqlite",
    pytest.param("postgresql", marks=pytest.mark.postgresql),
    pytest.param("elasticsearch", marks=pytest.mark.elasticsearch),
]

ARRAY_PROVIDERS = [
    "memory",
    pytest.param("postgresql", marks=pytest.mark.postgresql),
    pytest.param("elasticsearch", marks=pytest.mark.elasticsearch),
]

REFUSED_LOOKUPS = [
    ({"history__any": "a"}, "any", "history"),
    ({"history__overlap": ["a"]}, "overlap", "history"),
    ({"history__contains": ["a"]}, "contains", "history"),
    ({"rows__any": {"k": 1}}, "any", "rows"),
]


@pytest.mark.parametrize("domain", ALL_PROVIDERS, indirect=True)
@pytest.mark.parametrize(("criteria", "lookup", "field"), REFUSED_LOOKUPS)
def test_element_lookup_on_free_form_list_raises(domain, criteria, lookup, field):
    repo = domain.repository_for(Ledger)
    repo.add(Ledger(name="first", history=["a", "b"], rows=[{"k": 1}]))

    with pytest.raises(
        NotImplementedError, match=f"Lookup `{lookup}` on `{field}` is not supported"
    ):
        repo.query.filter(**criteria).all()


def _names(items: list[Ledger]) -> list[str]:
    return sorted(item.name for item in items)


@pytest.mark.parametrize("domain", ARRAY_PROVIDERS, indirect=True)
class TestTypedListKeepsElementLookups:
    @pytest.fixture(autouse=True)
    def ledgers(self, domain):
        repo = domain.repository_for(Ledger)
        repo.add(Ledger(name="first", history=["x"], tags=["a", "b"]))
        repo.add(Ledger(name="second", history=["x"], tags=["c"]))

    def test_any(self, domain):
        items = domain.repository_for(Ledger).query.filter(tags__any="a").all().items
        assert _names(items) == ["first"]

    def test_overlap(self, domain):
        query = domain.repository_for(Ledger).query
        items = query.filter(tags__overlap=["a", "z"]).all().items
        assert _names(items) == ["first"]


@pytest.mark.parametrize(
    ("domain", "value"),
    [
        ("memory", "a"),
        pytest.param("postgresql", ["a"], marks=pytest.mark.postgresql),
    ],
    indirect=["domain"],
)
def test_contains_on_typed_list_keeps_working(domain, value):
    repo = domain.repository_for(Ledger)
    repo.add(Ledger(name="first", history=["x"], tags=["a", "b"]))
    repo.add(Ledger(name="second", history=["x"], tags=["c"]))

    items = repo.query.filter(tags__contains=value).all().items

    assert _names(items) == ["first"]


@pytest.mark.parametrize("domain", ["memory"], indirect=True)
class TestEveryEntryPointRefuses:
    @pytest.fixture
    def repo(self, domain):
        repo = domain.repository_for(Ledger)
        repo.add(Ledger(name="first", history=["a"]))
        return repo

    def test_filter_with_positional_q(self, repo):
        with pytest.raises(NotImplementedError, match="Lookup `any` on `history`"):
            repo.query.filter(Q(history__any="a"))

    def test_exclude_with_nested_negated_q(self, repo):
        with pytest.raises(NotImplementedError, match="Lookup `overlap` on `history`"):
            repo.query.exclude(Q(name="x") & ~Q(history__overlap=["a"]))

    def test_filter_with_deeply_nested_q(self, repo):
        with pytest.raises(NotImplementedError, match="Lookup `any` on `history`"):
            repo.query.filter(Q(Q(Q(name="x") | Q(history__any="a"))))

    def test_exclude_with_keyword(self, repo):
        with pytest.raises(NotImplementedError, match="Lookup `any` on `history`"):
            repo.query.exclude(history__any="a")

    def test_exists(self, repo):
        with pytest.raises(NotImplementedError, match="Lookup `contains` on `history`"):
            repo.exists(Q(history__contains=["a"]))

    def test_find(self, repo):
        with pytest.raises(NotImplementedError, match="Lookup `any` on `history`"):
            repo.find(Q(history__any="a"))

    def test_find_by(self, repo):
        with pytest.raises(NotImplementedError, match="Lookup `any` on `history`"):
            repo.find_by(history__any="a")

    def test_dao_find_by(self, repo):
        with pytest.raises(NotImplementedError, match="Lookup `any` on `history`"):
            repo._dao.find_by(history__any="a")

    def test_q_leaf_given_as_a_list_pair(self, repo):
        with pytest.raises(NotImplementedError, match="Lookup `any` on `history`"):
            repo.query.filter(Q(["history__any", "a"]))

    def test_positional_q_by_attribute_name(self, domain):
        repo = domain.repository_for(Archive)
        repo.add(Archive(name="first", entries=["a"]))

        with pytest.raises(NotImplementedError, match="Lookup `any` on `entry_list`"):
            repo.query.filter(Q(entry_list__any="a"))


@pytest.mark.parametrize("domain", ["memory"], indirect=True)
@pytest.mark.parametrize("field", ["typing_list", "optional_items", "object_list"])
def test_each_spelling_of_a_free_form_list_refuses(domain, field):
    query = domain.repository_for(Variants).query

    with pytest.raises(NotImplementedError, match=f"Lookup `any` on `{field}`"):
        query.filter(**{f"{field}__any": "a"})


@pytest.mark.parametrize("domain", ["memory"], indirect=True)
def test_a_union_of_a_list_and_a_dict_is_not_refused(domain):
    query = domain.repository_for(Variants).query

    query.filter(list_or_dict__contains="a")


@pytest.mark.parametrize(
    "domain",
    ["memory", "sqlite", pytest.param("postgresql", marks=pytest.mark.postgresql)],
    indirect=True,
)
@pytest.mark.parametrize("lookup", ["any", "contains"])
def test_element_lookup_on_value_object_free_form_list_raises(domain, lookup):
    query = domain.repository_for(Shelf).query

    with pytest.raises(
        NotImplementedError, match=f"Lookup `{lookup}` on `labels_tags` is not"
    ):
        query.filter(**{f"labels_tags__{lookup}": "a"})


@pytest.mark.parametrize("domain", ["memory"], indirect=True)
def test_value_object_free_form_list_refuses_in_a_q(domain):
    query = domain.repository_for(Shelf).query

    with pytest.raises(NotImplementedError, match="Lookup `any` on `labels_tags`"):
        query.filter(~Q(labels_tags__any="a"))


@pytest.mark.parametrize(
    "domain",
    ["memory", "sqlite", pytest.param("postgresql", marks=pytest.mark.postgresql)],
    indirect=True,
)
def test_isnull_finds_a_free_form_list_set_to_none(domain):
    repo = domain.repository_for(Ledger)
    repo.add(Ledger(name="first", history=["x"], rows=None))
    repo.add(Ledger(name="second", history=["x"], rows=[{"k": 1}]))

    items = repo.query.filter(rows__isnull=True).all().items

    assert _names(items) == ["first"]


@pytest.mark.parametrize("domain", ["memory"], indirect=True)
class TestOtherLookupsOnFreeFormListPass:
    @pytest.fixture
    def repo(self, domain):
        repo = domain.repository_for(Ledger)
        repo.add(Ledger(name="first", history=[1, 2]))
        repo.add(Ledger(name="second", history=["x"]))
        return repo

    def test_exact(self, repo):
        items = repo.query.filter(history=[1, 2]).all().items
        assert _names(items) == ["first"]

    def test_isnull(self, repo):
        items = repo.query.filter(rows__isnull=True).all().items
        assert _names(items) == ["first", "second"]

    def test_positional_q_with_unknown_name_keeps_its_error(self, repo):
        query = repo.query.filter(Q(unknown__any="a"))

        with pytest.raises(KeyError, match="unknown"):
            query.all()
