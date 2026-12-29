import traceback
import uuid

import pytest
from elasticsearch import Elasticsearch

from protean import Aggregate, Domain, Entity, Projection, Subscriber
from protean.adapters.database.elasticsearch import ESDatabase
from protean.exceptions import ConfigurationError
from protean.fields import auto, field
from tests.shared import initialize_domain, provider_adapter

from .elements import Alien, Person


@pytest.mark.elasticsearch
class TestESDatabase:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Person)
        test_domain.register(Alien)
        test_domain.init(traverse=False)

    def test_provider_type_is_elasticsearch(self, test_domain):
        provider = test_domain.databases["default"]
        assert isinstance(provider._adapter, ESDatabase)

    def test_provider_get_connection_returns_elasticsearch_client(self, test_domain):
        conn = test_domain.databases["default"].get_connection()
        assert conn is not None
        assert isinstance(conn, Elasticsearch)

    @pytest.mark.no_test_domain
    def test_exception_on_invalid_elasticsearch_provider(self):
        domain = Domain()
        domain.config["databases"]["default"] = {
            "provider": "elasticsearch",
            "database_uri": '{"hosts": ["imaginary:abc"]}',
        }
        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        assert "Invalid Elasticsearch connection configuration" in str(exc.value)
        # The host configuration (which may carry credentials) must not leak
        # into the error message.
        assert "imaginary" not in str(exc.value)

    def test_keyword_fields_precomputed_for_constructed_model(self, test_domain):
        provider = provider_adapter(test_domain, "default")

        person_model_cls = provider.model_for(Person)

        assert hasattr(person_model_cls, "_keyword_fields")
        keyword_fields = person_model_cls._keyword_fields

        # Strings map to Keyword, so no field needs the ``.keyword`` subfield.
        assert keyword_fields == set()

    def test_keyword_fields_cached_on_dao_database_model(self, test_domain):
        dao = test_domain.repository_for(Person)._dao

        assert hasattr(dao.database_model_cls, "_keyword_fields")
        keyword_fields = dao.database_model_cls._keyword_fields

        assert keyword_fields == set()

    def test_a_short_string_needs_no_keyword_sub_field(self, test_domain):
        keyword_fields = test_domain.repository_for(
            Person
        )._database_model._keyword_fields

        assert isinstance(keyword_fields, set)

        assert keyword_fields == set()

    def test_keyword_fields_cached_across_dao_instances(self, test_domain):
        dao1 = test_domain.repository_for(Person)._dao
        dao2 = test_domain.repository_for(Person)._dao

        assert hasattr(dao1.database_model_cls, "_keyword_fields")
        assert hasattr(dao2.database_model_cls, "_keyword_fields")

        assert (
            dao1.database_model_cls._keyword_fields
            is dao2.database_model_cls._keyword_fields
        )


class ESOrder(Aggregate, event_sourced=True):
    name: str
    items: list["ESLineItem"] = field(default_factory=list)


class ESLineItem(Entity, part_of=ESOrder):
    sku: str


class CacheLeaderboard(Projection, cache="default"):
    entry_id: uuid.UUID = auto(identifier=True)
    score: int | None = None


@pytest.mark.elasticsearch
@pytest.mark.no_test_domain
class TestCreateArtifactsEventSourcedFilter:
    def test_create_artifacts_skips_event_sourced_aggregates(self):
        domain = initialize_domain(name="ES-EventSourced-Test", root_path=__file__)

        try:
            domain.register(Person)
            domain.register(ESOrder)
            domain.register(ESLineItem)
            domain.init(traverse=False)

            with domain.domain_context():
                provider = provider_adapter(domain, "default")
                conn = provider.get_connection()

                try:
                    # The event store holds event-sourced aggregates and their
                    # entities, so they get no index.
                    provider.create_schema()

                    person_model = domain.repository_for(Person)._database_model
                    assert conn.indices.exists(index=person_model._index._name)

                    es_order_schema = provider.namespaced_schema_name("es_order")
                    assert not conn.indices.exists(index=es_order_schema)

                    es_line_item_schema = provider.namespaced_schema_name(
                        "es_line_item"
                    )
                    assert not conn.indices.exists(index=es_line_item_schema)
                finally:
                    provider.drop_schema()
        finally:
            domain.close()


@pytest.mark.elasticsearch
@pytest.mark.no_test_domain
class TestCreateArtifactsCacheBackedProjectionFilter:
    def test_create_artifacts_skips_cache_backed_projection(self):
        """Index setup skips a cache-backed projection and creates the aggregate's index.

        A lookup of the projection's ``None`` provider once raised ``KeyError``
        and failed index setup for the whole domain.
        """
        domain = initialize_domain(name="ES-Cache-Projection-Test", root_path=__file__)

        try:
            domain.register(Person)
            domain.register(CacheLeaderboard)
            domain.init(traverse=False)

            with domain.domain_context():
                provider = provider_adapter(domain, "default")
                conn = provider.get_connection()

                try:
                    # The cache-backed projection has no provider, because its
                    # ``meta_.database`` is None.
                    provider.create_schema()

                    person_model = domain.repository_for(Person)._database_model
                    assert conn.indices.exists(index=person_model._index._name)

                    leaderboard_schema = provider.namespaced_schema_name(
                        CacheLeaderboard.meta_.schema_name
                    )
                    assert not conn.indices.exists(index=leaderboard_schema)

                    # The data reset skips the cache-backed projection the same way,
                    # because the projection has no index to clear.
                    provider.clear()
                    assert conn.indices.exists(index=person_model._index._name)
                finally:
                    provider.drop_schema()
        finally:
            domain.close()


class ESAuditLog(Subscriber, stream="audit", idempotent=True):
    def __call__(self, payload: dict) -> None:
        pass


class ESAbstractRecord(Aggregate):
    label: str | None = None


class ESShelf(Aggregate):
    name: str
    items: list["ESShelfItem"] = field(default_factory=list)


class ESShelfItem(Entity, part_of=ESShelf):
    sku: str


class ESShelfSummary(Projection):
    shelf_id: uuid.UUID = auto(identifier=True)
    item_count: int | None = None


def _domain_with_prefix(name: str, prefix: str) -> Domain:
    """Build a test domain whose index names start with ``prefix``.

    The prefix keeps the domain's indices apart from the module's shared indices.
    """
    domain = initialize_domain(name=name, root_path=__file__)
    domain.config["databases"]["default"]["NAMESPACE_PREFIX"] = prefix
    return domain


def _prefixed_indices(conn: Elasticsearch, prefix: str) -> list[str]:
    return sorted(conn.indices.get(index=f"{prefix}_*").keys())


def _delete_prefixed_indices(conn: Elasticsearch, prefix: str) -> None:
    for index in _prefixed_indices(conn, prefix):
        conn.indices.delete(index=index)


@pytest.mark.elasticsearch
@pytest.mark.no_test_domain
class TestSchemaCommandsCoverInternalIndices:
    """``create_schema``, ``clear`` and ``drop_schema`` cover the same indices."""

    def test_schema_commands_cover_entity_and_projection_indices(self):
        prefix = "es_entity_projection"
        domain = _domain_with_prefix("ES-Entity-Projection-Test", prefix)
        try:
            domain.register(ESShelf)
            domain.register(ESShelfItem)
            domain.register(ESShelfSummary)
            domain.init(traverse=False)

            with domain.domain_context():
                provider = provider_adapter(domain, "default")
                conn = provider.get_connection()

                try:
                    provider.create_schema()

                    expected = sorted(
                        domain.repository_for(cls)._database_model._index._name
                        for cls in (ESShelf, ESShelfItem, ESShelfSummary)
                    )
                    assert len(set(expected)) == 3
                    assert _prefixed_indices(conn, prefix) == expected

                    for index in expected:
                        conn.index(index=index, document={"name": "x"}, refresh=True)
                        assert conn.count(index=index)["count"] == 1

                    provider.clear()

                    assert _prefixed_indices(conn, prefix) == expected
                    for index in expected:
                        assert conn.count(index=index)["count"] == 0

                    provider.drop_schema()

                    assert _prefixed_indices(conn, prefix) == []
                finally:
                    _delete_prefixed_indices(conn, prefix)
        finally:
            domain.close()

    def test_drop_schema_deletes_the_outbox_index(self):
        prefix = "es_outbox_drop"
        domain = _domain_with_prefix("ES-Outbox-Drop-Test", prefix)
        domain.config["server"]["default_subscription_type"] = "stream"
        try:
            domain.register(Person)
            domain.init(traverse=False)

            with domain.domain_context():
                provider = provider_adapter(domain, "default")
                conn = provider.get_connection()

                try:
                    provider.create_schema()

                    outbox_index = domain._get_outbox_repo("default")._database_model
                    outbox_name = outbox_index._index._name
                    assert outbox_name.startswith(f"{prefix}_")
                    assert conn.indices.exists(index=outbox_name)

                    provider.drop_schema()

                    assert _prefixed_indices(conn, prefix) == []
                finally:
                    _delete_prefixed_indices(conn, prefix)
        finally:
            domain.close()

    def test_clear_empties_the_outbox_index(self):
        prefix = "es_outbox_clear"
        domain = _domain_with_prefix("ES-Outbox-Clear-Test", prefix)
        domain.config["server"]["default_subscription_type"] = "stream"
        try:
            domain.register(Person)
            domain.init(traverse=False)

            with domain.domain_context():
                provider = provider_adapter(domain, "default")
                conn = provider.get_connection()

                try:
                    provider.create_schema()

                    outbox_model = domain._get_outbox_repo("default")._database_model
                    outbox_name = outbox_model._index._name
                    conn.index(
                        index=outbox_name, document={"type": "Test.Event"}, refresh=True
                    )
                    assert conn.count(index=outbox_name)["count"] == 1

                    provider.clear()

                    assert conn.indices.exists(index=outbox_name)
                    assert conn.count(index=outbox_name)["count"] == 0
                finally:
                    _delete_prefixed_indices(conn, prefix)
        finally:
            domain.close()

    def test_drop_schema_deletes_the_processed_message_index(self):
        prefix = "es_processed_drop"
        domain = _domain_with_prefix("ES-Processed-Message-Drop-Test", prefix)
        try:
            domain.register(Person)
            domain.register(ESAuditLog)
            domain.init(traverse=False)

            with domain.domain_context():
                provider = provider_adapter(domain, "default")
                conn = provider.get_connection()

                try:
                    provider.create_schema()

                    marker_model = domain._get_processed_message_repo(
                        "default"
                    )._database_model
                    marker_name = marker_model._index._name
                    assert marker_name.startswith(f"{prefix}_")
                    assert conn.indices.exists(index=marker_name)

                    provider.drop_schema()

                    assert _prefixed_indices(conn, prefix) == []
                finally:
                    _delete_prefixed_indices(conn, prefix)
        finally:
            domain.close()

    def test_clear_empties_the_processed_message_index(self):
        prefix = "es_processed_clear"
        domain = _domain_with_prefix("ES-Processed-Message-Clear-Test", prefix)
        try:
            domain.register(Person)
            domain.register(ESAuditLog)
            domain.init(traverse=False)

            with domain.domain_context():
                provider = provider_adapter(domain, "default")
                conn = provider.get_connection()

                try:
                    provider.create_schema()

                    marker_model = domain._get_processed_message_repo(
                        "default"
                    )._database_model
                    marker_name = marker_model._index._name
                    conn.index(
                        index=marker_name, document={"handler_name": "x"}, refresh=True
                    )
                    assert conn.count(index=marker_name)["count"] == 1

                    provider.clear()

                    assert conn.indices.exists(index=marker_name)
                    assert conn.count(index=marker_name)["count"] == 0
                finally:
                    _delete_prefixed_indices(conn, prefix)
        finally:
            domain.close()

    def test_create_schema_skips_an_abstract_aggregate(self):
        prefix = "es_abstract"
        domain = _domain_with_prefix("ES-Abstract-Aggregate-Test", prefix)
        try:
            domain.register(Person)
            # `register()` refuses a class declared abstract, so only its
            # `abstract` option puts an abstract aggregate in the registry.
            domain.register(ESAbstractRecord, abstract=True)
            domain.init(traverse=False)

            with domain.domain_context():
                provider = provider_adapter(domain, "default")
                conn = provider.get_connection()

                try:
                    provider.create_schema()

                    person_model = domain.repository_for(Person)._database_model
                    assert _prefixed_indices(conn, prefix) == [
                        person_model._index._name
                    ]
                finally:
                    _delete_prefixed_indices(conn, prefix)
        finally:
            domain.close()


def _base_urls(hosts, **options):
    """Build an ``ESDatabase`` for ``hosts`` and return its client's node base URLs.

    Building the provider creates the client and opens no connection.
    """
    config = {
        "provider": "elasticsearch",
        "database_uri": {"hosts": hosts},
        **options,
    }
    provider = ESDatabase("default", Domain(), config)
    return [node.base_url for node in provider._client.transport.node_pool.all()]


@pytest.mark.elasticsearch
@pytest.mark.no_test_domain
class TestElasticsearchHostNormalization:
    @pytest.mark.parametrize(
        "host, base_url",
        [
            ("localhost", "http://localhost:9200"),
            ("localhost:9201", "http://localhost:9201"),
            ("http://es", "http://es:9200"),
            ("http://es:9200", "http://es:9200"),
            ("HTTP://es", "http://es:9200"),
            ("http://[::1]", "http://[::1]:9200"),
            ("http://[::1]:9201", "http://[::1]:9201"),
        ],
    )
    def test_string_host_gets_a_scheme_and_a_port(self, host, base_url):
        assert _base_urls([host]) == [base_url]

    def test_https_url_without_a_port_keeps_the_client_default(self):
        # For an https URL with no port, the client uses port 443. Hosted
        # services such as Elastic Cloud listen on that port.
        assert _base_urls(["https://es"]) == ["https://es:443"]

    def test_bare_host_with_use_ssl_gets_https_and_port_9200(self):
        assert _base_urls(["localhost"], USE_SSL=True) == ["https://localhost:9200"]

    def test_credentials_are_kept_when_the_port_is_added(self):
        config = {
            "provider": "elasticsearch",
            "database_uri": {"hosts": ["http://elastic:secret@es"]},
        }
        provider = ESDatabase("default", Domain(), config)

        [node] = provider._client.transport.node_pool.all()
        # The client moves the credentials into an authorization header.
        assert node.base_url == "http://es:9200"
        assert node.config.headers["authorization"].startswith("Basic ")

    def test_dict_host_is_passed_unchanged(self):
        host = {"host": "es", "port": 9201, "scheme": "http"}

        assert _base_urls([host]) == ["http://es:9201"]

    def test_non_numeric_port_is_left_for_the_client_to_reject(self):
        # The host sits on its own line so the traceback's source line for
        # the call below does not quote it.
        host = "http://elastic:secret@imaginary:abc"
        with pytest.raises(ConfigurationError) as exc:
            _base_urls([host])

        assert "Invalid Elasticsearch connection configuration" in str(exc.value)
        assert "imaginary" not in str(exc.value)
        assert "secret" not in str(exc.value)
        # A logged traceback must not print the client's message either.
        formatted = "".join(traceback.format_exception(exc.value))
        assert "secret" not in formatted
