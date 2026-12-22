import pytest

from .aggregate_elements_with_value_objects import File, Resource


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Resource)
    test_domain.init(traverse=False)


class TestAggregatesWithValueObjects:
    def test_that_value_object_can_be_embedded_within_aggregate(self):
        resource = Resource(
            title="Resource 1", associated_file=File(url="/server/1.pdf", type="PDF")
        )

        assert resource is not None

    def test_that_embedded_value_objects_are_unique(self):
        resource1 = Resource(
            title="Resource 1", associated_file=File(url="/server/1.pdf", type="PDF")
        )
        resource2 = Resource(
            title="Resource 2", associated_file=File(url="/server/2.pdf", type="PDF")
        )

        assert resource1.associated_file is not None
        assert resource2.associated_file is not None
        assert resource1.associated_file != resource2.associated_file
        assert resource1.associated_file.url == "/server/1.pdf"
        assert resource2.associated_file.url == "/server/2.pdf"

    def test_that_embedded_object_columns_are_stored(self, test_domain):
        resource = Resource(
            title="Resource 1", associated_file=File(url="/server/1.pdf", type="PDF")
        )
        model_cls = test_domain.repository_for(Resource)._dao.database_model_cls

        row = model_cls._entity_to_dict(resource)

        assert row["associated_file_url"] == "/server/1.pdf"
        assert row["associated_file_type"] == "PDF"
        assert "associated_file_url" not in resource.__dict__

    def test_that_an_unset_embedded_object_stores_empty_columns(self, test_domain):
        resource = Resource(title="Resource 2")
        model_cls = test_domain.repository_for(Resource)._dao.database_model_cls

        row = model_cls._entity_to_dict(resource)

        assert row["associated_file_url"] is None
        assert row["associated_file_type"] is None
