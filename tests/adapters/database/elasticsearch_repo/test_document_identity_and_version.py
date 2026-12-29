"""A load of a document whose ``_source`` holds no identifier or no version."""

import pytest

from protean import Aggregate
from protean.fields import field
from tests.shared import provider_adapter


class IdentityClient(Aggregate):
    name: str | None = field(max_length=50, default=None)


@pytest.fixture
def repository(test_domain):
    """Yield the repository, with the index created before and dropped after."""
    test_domain.register(IdentityClient)
    test_domain.init(traverse=False)

    adapter = provider_adapter(test_domain)
    adapter.create_schema()
    try:
        yield test_domain.repository_for(IdentityClient)
    finally:
        adapter.drop_schema()


def _index_document(domain, repository, identifier, document):
    provider_adapter(domain).get_connection().index(
        index=repository._database_model._index._name,
        id=identifier,
        document=document,
        refresh=True,
    )


@pytest.mark.elasticsearch
def test_the_document_id_is_the_identifier(test_domain, repository):
    identifier = IdentityClient(name="unsaved").id
    _index_document(
        test_domain, repository, str(identifier), {"name": "Ann", "entity_version": 4}
    )

    # ``get`` filters on the stored ``id``, which this document leaves out.
    [loaded] = repository.query.filter(name="Ann").all()

    assert loaded.id == identifier
    assert (loaded.name, loaded._version) == ("Ann", 4)


@pytest.mark.elasticsearch
def test_a_document_without_a_version_loads_as_never_versioned(test_domain, repository):
    identifier = IdentityClient(name="unsaved").id
    _index_document(
        test_domain, repository, str(identifier), {"id": str(identifier), "name": "Ann"}
    )

    loaded = repository.get(identifier)

    assert loaded.name == "Ann"
    assert loaded._version == -1
