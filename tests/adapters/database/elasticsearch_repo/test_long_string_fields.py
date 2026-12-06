import contextlib
from typing import Annotated

import pytest
from elasticsearch.dsl import Keyword, Text
from elasticsearch.exceptions import NotFoundError
from pydantic import Field

from protean.core.aggregate import BaseAggregate
from protean.core.database_model import BaseDatabaseModel
from protean.core.value_object import BaseValueObject
from protean.fields import Auto, Identifier, List, String, ValueObject
from protean.fields import Text as TextField
from protean.utils.query import Q
from tests.shared import provider_adapter

LONG_A = "a" * 40000
LONG_AB = "a" * 39999 + "b"
SHORT = "short"
# 20000 two-byte characters make 40000 bytes in UTF-8.
LONG_E = "é" * 20000


class Article(BaseAggregate):
    body = TextField()
    summary = String(max_length=None)
    title = String()
    code = String(max_length=8191)
    over_limit = String(max_length=8192)
    note = String(max_length=10000)
    ref = Identifier()
    remark: str | None = None
    subtitle: Annotated[str, Field(max_length=50000)] | None = None
    rank: Annotated[int, Field(ge=0)] | None = None
    caption: Annotated[str, Field(max_length=100)] | None = None
    aside: Annotated[str | None, "metadata"] | None = None


class Post(BaseAggregate):
    headline = String(max_length=50)
    body = TextField()
    story = TextField()


class PostModel(BaseDatabaseModel):
    headline = Text(fields={"keyword": Keyword()})


class Tagged(BaseAggregate):
    tags = List(content_type=String())


class TaggedModel(BaseDatabaseModel):
    tags = Text(fields={"keyword": Keyword()})


class Memo(BaseAggregate):
    body = TextField()


class MemoModel(BaseDatabaseModel):
    body = Keyword()


class Address(BaseValueObject):
    street = TextField()


class Shop(BaseAggregate):
    address = ValueObject(Address)


class Ticket(BaseAggregate):
    serial = Auto()


def _drop_index(provider, model_cls):
    with contextlib.suppress(NotFoundError):
        model_cls._index.delete(using=provider.get_connection())


@pytest.fixture
def article_repo(test_domain):
    test_domain.register(Article)
    test_domain.init(traverse=False)
    provider = provider_adapter(test_domain, "default")
    provider.create_schema()

    repository = test_domain.repository_for(Article)
    yield repository

    _drop_index(provider, repository._dao.database_model_cls)


def _stored_properties(repository) -> dict:
    model_cls = repository._dao.database_model_cls
    index_name = model_cls._index._name
    conn = repository._dao.provider.get_connection()
    mapping = conn.indices.get_mapping(index=index_name)
    return mapping[index_name]["mappings"]["properties"]


def _assert_text_with_wildcard(props: dict, name: str) -> None:
    assert props[name]["type"] == "text"
    assert props[name]["fields"]["keyword"]["type"] == "wildcard"


@pytest.mark.elasticsearch
class TestLongStringMapping:
    def test_unbounded_strings_map_to_text_with_a_wildcard_subfield(self, article_repo):
        props = _stored_properties(article_repo)

        _assert_text_with_wildcard(props, "body")
        _assert_text_with_wildcard(props, "summary")
        _assert_text_with_wildcard(props, "remark")
        _assert_text_with_wildcard(props, "subtitle")
        _assert_text_with_wildcard(props, "aside")

    def test_strings_up_to_8191_characters_keep_keyword(self, article_repo):
        props = _stored_properties(article_repo)

        assert props["title"] == {"type": "keyword"}
        assert props["code"] == {"type": "keyword"}
        assert props["caption"] == {"type": "keyword"}

    def test_strings_over_8191_characters_map_to_text(self, article_repo):
        props = _stored_properties(article_repo)

        _assert_text_with_wildcard(props, "over_limit")
        _assert_text_with_wildcard(props, "note")

    def test_identifiers_keep_keyword(self, article_repo):
        props = _stored_properties(article_repo)

        assert props["id"] == {"type": "keyword"}
        assert props["ref"] == {"type": "keyword"}

    def test_keyword_fields_list_only_the_long_strings(self, article_repo):
        keyword_fields = article_repo._dao.database_model_cls._keyword_fields

        assert keyword_fields == {
            "body",
            "summary",
            "over_limit",
            "note",
            "remark",
            "subtitle",
            "aside",
        }

    def test_an_optional_annotated_field_maps_to_its_wrapped_type(self, article_repo):
        assert _stored_properties(article_repo)["rank"] == {"type": "integer"}

    def test_a_non_identity_auto_field_keeps_keyword(self, test_domain):
        test_domain.register(Ticket)
        test_domain.init(traverse=False)
        provider = provider_adapter(test_domain, "default")
        provider.create_schema()
        repository = test_domain.repository_for(Ticket)
        try:
            props = _stored_properties(repository)

            assert props["serial"] == {"type": "keyword"}
        finally:
            _drop_index(provider, repository._dao.database_model_cls)


@pytest.mark.elasticsearch
class TestLongStringPersistence:
    @pytest.mark.parametrize("size", [32766, 40000])
    def test_text_field_saves_and_loads_a_long_value(self, article_repo, size):
        article = Article(body="x" * size)
        article_repo.add(article)

        assert len(article_repo.get(article.id).body) == size

    def test_unbounded_string_saves_and_loads_a_long_value(self, article_repo):
        article = Article(summary="y" * 40000)
        article_repo.add(article)

        assert article_repo.get(article.id).summary == "y" * 40000

    def test_optional_annotated_string_saves_and_loads_a_long_value(self, article_repo):
        article = Article(subtitle="z" * 40000)
        article_repo.add(article)

        assert article_repo.get(article.id).subtitle == "z" * 40000


@pytest.mark.elasticsearch
class TestLongStringQueries:
    @pytest.fixture
    def articles(self, article_repo):
        saved = [Article(body=body) for body in (LONG_A, LONG_AB, SHORT, LONG_E)]
        for article in saved:
            article_repo.add(article)
        return saved

    def _ids(self, article_repo, **filters):
        return [a.id for a in article_repo.query.filter(**filters).all().items]

    def test_exact_matches_a_long_value(self, article_repo, articles):
        assert self._ids(article_repo, body=LONG_A) == [articles[0].id]

    def test_exact_matches_a_long_multibyte_value(self, article_repo, articles):
        assert self._ids(article_repo, body=LONG_E) == [articles[3].id]

    def test_in_matches_long_and_short_values(self, article_repo, articles):
        ids = self._ids(article_repo, body__in=[SHORT, LONG_AB])

        assert sorted(ids) == sorted([articles[1].id, articles[2].id])

    def test_startswith_matches_the_prefix(self, article_repo, articles):
        assert self._ids(article_repo, body__startswith="sho") == [articles[2].id]

    def test_order_by_sorts_by_the_string_value(self, article_repo, articles):
        expected = [a.id for a in sorted(articles, key=lambda a: a.body)]

        ascending = article_repo.query.order_by("body").all().items
        descending = article_repo.query.order_by("-body").all().items

        assert [a.id for a in ascending] == expected
        assert [a.id for a in descending] == list(reversed(expected))

    def test_delete_top_follows_a_descending_sort(self, article_repo, articles):
        dao = article_repo._dao
        deleted = dao.delete_top(Q(), limit=1, order_by="-body")

        remaining = {a.id for a in article_repo.query.all().items}
        highest = max(articles, key=lambda a: a.body)
        assert deleted == 1
        assert remaining == {a.id for a in articles} - {highest.id}


@pytest.mark.elasticsearch
class TestLongStringRangeAndCaseInsensitiveLookups:
    @pytest.fixture
    def articles(self, article_repo):
        saved = [Article(body="Alpha"), Article(body="beta")]
        for article in saved:
            article_repo.add(article)
        return saved

    def _ids(self, article_repo, **filters):
        return [a.id for a in article_repo.query.filter(**filters).all().items]

    def test_iexact(self, article_repo, articles):
        assert self._ids(article_repo, body__iexact="alpha") == [articles[0].id]

    def test_icontains(self, article_repo, articles):
        assert self._ids(article_repo, body__icontains="ALP") == [articles[0].id]

    def test_gt(self, article_repo, articles):
        assert self._ids(article_repo, body__gt="Alpha") == [articles[1].id]

    def test_gte(self, article_repo, articles):
        ids = self._ids(article_repo, body__gte="Alpha")

        assert sorted(ids) == sorted(a.id for a in articles)

    def test_lt(self, article_repo, articles):
        assert self._ids(article_repo, body__lt="beta") == [articles[0].id]

    def test_lte(self, article_repo, articles):
        ids = self._ids(article_repo, body__lte="beta")

        assert sorted(ids) == sorted(a.id for a in articles)


@pytest.mark.elasticsearch
class TestCustomModelKeywordSubfield:
    @pytest.fixture
    def post_repo(self, test_domain):
        test_domain.register(Post)
        test_domain.register_database_model(
            PostModel, part_of=Post, schema_name="long_string_posts"
        )
        test_domain.init(traverse=False)
        provider = provider_adapter(test_domain, "default")
        provider.create_schema()

        repository = test_domain.repository_for(Post)
        yield repository

        _drop_index(provider, repository._dao.database_model_cls)

    @pytest.fixture
    def posts(self, post_repo):
        saved = [
            Post(headline="Beta release", body="beta " + LONG_A, story="Beta"),
            Post(headline="alpha", body="alpha", story="Alpha"),
        ]
        for post in saved:
            post_repo.add(post)
        return saved

    def _ids(self, post_repo, **filters):
        return [p.id for p in post_repo.query.filter(**filters).all().items]

    def test_keyword_fields_hold_custom_text_and_built_long_strings(self, post_repo):
        keyword_fields = post_repo._dao.database_model_cls._keyword_fields

        assert keyword_fields == {"headline", "body", "story"}

    def test_iexact_on_a_custom_text_field_reads_the_subfield(self, post_repo, posts):
        assert self._ids(post_repo, headline__iexact="BETA release") == [posts[0].id]

    def test_order_by_a_custom_text_field_reads_the_subfield(self, post_repo, posts):
        items = post_repo.query.order_by("headline").all().items

        # The ``keyword`` sub-field sorts by code point: "Beta release" before "alpha".
        assert [p.id for p in items] == [posts[0].id, posts[1].id]

    def test_built_long_string_on_a_custom_model_matches_exactly(
        self, post_repo, posts
    ):
        assert self._ids(post_repo, body="beta " + LONG_A) == [posts[0].id]
        assert self._ids(post_repo, story__gt="Alpha") == [posts[0].id]


@pytest.mark.elasticsearch
class TestLookupsReadTheWildcardSubfield:
    """Values whose results differ between the analyzed field and its sub-field.

    The analyzed field holds the lowercase tokens ``alpha``, ``zeta``,
    ``gamma`` and ``beta``. The sub-field holds each whole value and compares
    by code point, so ``"Zeta gamma"`` sorts before ``"beta"``.
    """

    @pytest.fixture
    def articles(self, article_repo):
        saved = [
            Article(body="Alpha"),
            Article(body="Zeta gamma"),
            Article(body="beta"),
        ]
        for article in saved:
            article_repo.add(article)
        return saved

    def _ids(self, article_repo, **filters):
        items = article_repo.query.filter(**filters).all().items
        return sorted(a.id for a in items)

    def _expected(self, articles, *positions):
        return sorted(articles[i].id for i in positions)

    def test_iexact_matches_the_whole_value(self, article_repo, articles):
        ids = self._ids(article_repo, body__iexact="zeta GAMMA")

        assert ids == self._expected(articles, 1)

    def test_icontains_matches_across_words(self, article_repo, articles):
        ids = self._ids(article_repo, body__icontains="A GAM")

        assert ids == self._expected(articles, 1)

    def test_gt(self, article_repo, articles):
        ids = self._ids(article_repo, body__gt="Alpha")

        assert ids == self._expected(articles, 1, 2)

    def test_gte(self, article_repo, articles):
        ids = self._ids(article_repo, body__gte="Zeta gamma")

        assert ids == self._expected(articles, 1, 2)

    def test_lt(self, article_repo, articles):
        ids = self._ids(article_repo, body__lt="beta")

        assert ids == self._expected(articles, 0, 1)

    def test_lte(self, article_repo, articles):
        ids = self._ids(article_repo, body__lte="beta")

        assert ids == self._expected(articles, 0, 1, 2)

    def test_contains_matches_across_words(self, article_repo, articles):
        ids = self._ids(article_repo, body__contains="a gam")

        assert ids == self._expected(articles, 1)

    def test_startswith_matches_across_words(self, article_repo, articles):
        ids = self._ids(article_repo, body__startswith="Zeta g")

        assert ids == self._expected(articles, 1)

    def test_endswith_matches_across_words(self, article_repo, articles):
        ids = self._ids(article_repo, body__endswith="a gamma")

        assert ids == self._expected(articles, 1)


@pytest.mark.elasticsearch
class TestEveryLongStringFieldReadsTheSubfield:
    """Each long-string kind matches a whole value that spans two words."""

    @pytest.mark.parametrize("field", ["summary", "over_limit", "note", "remark"])
    def test_startswith_matches_across_words(self, article_repo, field):
        matching = Article(**{field: "Zeta gamma"})
        other = Article(**{field: "gamma"})
        article_repo.add(matching)
        article_repo.add(other)

        items = article_repo.query.filter(**{f"{field}__startswith": "Zeta g"})

        assert [a.id for a in items.all().items] == [matching.id]


@pytest.mark.elasticsearch
class TestEmptyString:
    @pytest.fixture
    def articles(self, article_repo):
        saved = [Article(body=""), Article(body="x"), Article(title="no body")]
        for article in saved:
            article_repo.add(article)
        return saved

    def _ids(self, query):
        return sorted(a.id for a in query.all().items)

    def test_exact_matches_an_empty_string(self, article_repo, articles):
        ids = self._ids(article_repo.query.filter(body=""))

        assert ids == [articles[0].id]

    def test_iexact_matches_an_empty_string(self, article_repo, articles):
        ids = self._ids(article_repo.query.filter(body__iexact=""))

        assert ids == [articles[0].id]

    def test_in_matches_an_empty_string_and_other_values(self, article_repo, articles):
        ids = self._ids(article_repo.query.filter(body__in=["", "x"]))

        assert ids == sorted([articles[0].id, articles[1].id])

    def test_in_with_only_an_empty_string(self, article_repo, articles):
        ids = self._ids(article_repo.query.filter(body__in=[""]))

        assert ids == [articles[0].id]

    def test_exclude_drops_an_empty_string(self, article_repo, articles):
        ids = self._ids(article_repo.query.exclude(body=""))

        assert ids == sorted([articles[1].id, articles[2].id])


@pytest.mark.elasticsearch
class TestCustomKeywordSubfieldEmptyString:
    """A ``keyword`` sub-field matches ``""`` natively, also in a mixed array."""

    @pytest.fixture
    def tagged_repo(self, test_domain):
        test_domain.register(Tagged)
        test_domain.register_database_model(
            TaggedModel, part_of=Tagged, schema_name="long_string_tagged"
        )
        test_domain.init(traverse=False)
        provider = provider_adapter(test_domain, "default")
        provider.create_schema()

        repository = test_domain.repository_for(Tagged)
        yield repository

        _drop_index(provider, repository._dao.database_model_cls)

    @pytest.fixture
    def tagged(self, tagged_repo):
        saved = [Tagged(tags=["", "x"]), Tagged(tags=["y"])]
        for item in saved:
            tagged_repo.add(item)
        return saved

    @pytest.mark.parametrize("lookup", ["any", "overlap", "in"])
    def test_an_empty_element_matches_in_a_mixed_array(
        self, tagged_repo, tagged, lookup
    ):
        items = tagged_repo.query.filter(**{f"tags__{lookup}": [""]}).all().items

        assert [t.id for t in items] == [tagged[0].id]


@pytest.mark.elasticsearch
class TestValueObjectLongString:
    @pytest.fixture
    def shop_repo(self, test_domain):
        test_domain.register(Address)
        test_domain.register(Shop)
        test_domain.init(traverse=False)
        provider = provider_adapter(test_domain, "default")
        provider.create_schema()

        repository = test_domain.repository_for(Shop)
        yield repository

        _drop_index(provider, repository._dao.database_model_cls)

    def test_a_long_value_object_string_maps_to_text(self, shop_repo):
        _assert_text_with_wildcard(_stored_properties(shop_repo), "address_street")

    def test_a_long_value_object_string_matches_exactly(self, shop_repo):
        shops = [
            Shop(address=Address(street=LONG_A)),
            Shop(address=Address(street=LONG_AB)),
        ]
        for shop in shops:
            shop_repo.add(shop)

        items = shop_repo.query.filter(address_street=LONG_A).all().items

        assert [s.id for s in items] == [shops[0].id]


@pytest.mark.elasticsearch
class TestCustomModelRedefinesALongString:
    @pytest.fixture
    def memo_repo(self, test_domain):
        test_domain.register(Memo)
        test_domain.register_database_model(
            MemoModel, part_of=Memo, schema_name="long_string_memos"
        )
        test_domain.init(traverse=False)
        provider = provider_adapter(test_domain, "default")
        provider.create_schema()

        repository = test_domain.repository_for(Memo)
        yield repository

        _drop_index(provider, repository._dao.database_model_cls)

    def test_a_keyword_field_reads_the_field_itself(self, memo_repo):
        memos = [Memo(body="Zeta gamma"), Memo(body="gamma")]
        for memo in memos:
            memo_repo.add(memo)

        items = memo_repo.query.filter(body="Zeta gamma").all().items

        assert [m.id for m in items] == [memos[0].id]
        assert "body" not in memo_repo._dao.database_model_cls._keyword_fields
