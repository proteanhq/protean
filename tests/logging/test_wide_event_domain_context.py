import logging
from uuid import uuid4

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Event,
    EventHandler,
    Projection,
    Query,
    QueryHandler,
)
from protean.fields import auto, field
from protean.utils.globals import current_domain
from protean.utils.mixins import handle, read


class Product(Aggregate):
    product_id: str = auto(identifier=True)
    name: str | None = None
    status: str = "draft"

    def publish(self) -> None:
        self.status = "published"
        self.raise_(ProductPublished(product_id=self.product_id, name=self.name))

    def archive(self) -> None:
        self.status = "archived"
        self.raise_(ProductArchived(product_id=self.product_id))


class ProductPublished(Event, part_of=Product):
    product_id: str | None = None
    name: str | None = None


class ProductArchived(Event, part_of=Product):
    product_id: str | None = None


class PublishProduct(Command, part_of=Product):
    product_id: str = field(identifier=True)
    name: str | None = None


class PublishAndArchive(Command, part_of=Product):
    """Publish a product and then archive it, which raises two events."""

    product_id: str = field(identifier=True)
    name: str | None = None


class FailingPublish(Command, part_of=Product):
    product_id: str = field(identifier=True)


class PublishProductHandler(CommandHandler, part_of=Product):
    @handle(PublishProduct)
    def handle_publish(self, command: PublishProduct) -> None:
        repo = current_domain.repository_for(Product)
        product = Product(product_id=command.product_id, name=command.name)
        product.publish()
        repo.add(product)


class PublishAndArchiveHandler(CommandHandler, part_of=Product):
    @handle(PublishAndArchive)
    def handle_publish_and_archive(self, command: PublishAndArchive) -> None:
        repo = current_domain.repository_for(Product)
        product = Product(product_id=command.product_id, name=command.name)
        product.publish()
        product.archive()
        repo.add(product)


class FailingPublishHandler(CommandHandler, part_of=Product):
    @handle(FailingPublish)
    def handle_failing(self, command: FailingPublish) -> None:
        raise RuntimeError("Publish failed")


class LoadAndSaveHandler(CommandHandler, part_of=Product):
    """Add a product through the repository, then get it twice."""

    @handle(PublishProduct)
    def handle_publish(self, command: PublishProduct) -> None:
        repo = current_domain.repository_for(Product)
        product = Product(product_id=command.product_id, name=command.name)
        repo.add(product)
        repo.get(command.product_id)
        repo.get(command.product_id)


class ProductEventHandler(EventHandler, part_of=Product):
    @handle(ProductPublished)
    def on_published(self, event: ProductPublished) -> None:
        pass


class ProductSummary(Projection):
    product_id: str = auto(identifier=True)
    name: str | None = None


class GetProductById(Query, part_of=ProductSummary):
    product_id: str


class ProductQueryHandler(QueryHandler, part_of=ProductSummary):
    @read(GetProductById)
    def get_by_id(self, query: GetProductById) -> dict:
        return {"product_id": query.product_id, "name": "Test Product"}


def _access_records(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "protean.access"]


class TestAggregateTypeAndIdPopulated:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Product)
        test_domain.register(ProductPublished)
        test_domain.register(ProductArchived)
        test_domain.register(PublishProduct)
        test_domain.register(PublishProductHandler)
        test_domain.register(ProductEventHandler)
        test_domain.init(traverse=False)

    def test_aggregate_type_and_id_populated(self, test_domain, caplog):
        product_id = str(uuid4())
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            test_domain.process(PublishProduct(product_id=product_id, name="Widget"))

        records = _access_records(caplog)
        cmd_records = [r for r in records if r.kind == "command"]
        assert len(cmd_records) >= 1

        record = cmd_records[0]
        assert record.aggregate == "Product"
        assert record.aggregate_id == product_id


class TestEventsRaisedTracked:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Product)
        test_domain.register(ProductPublished)
        test_domain.register(ProductArchived)
        test_domain.register(PublishAndArchive)
        test_domain.register(PublishAndArchiveHandler)
        test_domain.init(traverse=False)

    def test_events_raised_tracked(self, test_domain, caplog):
        product_id = str(uuid4())
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            test_domain.process(
                PublishAndArchive(product_id=product_id, name="Archive Test")
            )

        records = _access_records(caplog)
        cmd_records = [r for r in records if r.kind == "command"]
        assert len(cmd_records) >= 1

        record = cmd_records[0]
        assert "ProductPublished" in record.events_raised
        assert "ProductArchived" in record.events_raised
        assert record.events_raised_count == 2


class TestRepoOperationsCounted:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Product)
        test_domain.register(ProductPublished)
        test_domain.register(ProductArchived)
        test_domain.register(PublishProduct)
        test_domain.register(LoadAndSaveHandler)
        test_domain.init(traverse=False)

    def test_repo_operations_counted(self, test_domain, caplog):
        product_id = str(uuid4())
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            test_domain.process(
                PublishProduct(product_id=product_id, name="Count Test")
            )

        records = _access_records(caplog)
        cmd_records = [r for r in records if r.kind == "command"]
        assert len(cmd_records) >= 1

        record = cmd_records[0]
        assert record.repo_operations["loads"] == 2
        assert record.repo_operations["saves"] >= 1


class TestUoWCommittedOnSuccess:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Product)
        test_domain.register(ProductPublished)
        test_domain.register(ProductArchived)
        test_domain.register(PublishProduct)
        test_domain.register(PublishProductHandler)
        test_domain.register(ProductEventHandler)
        test_domain.init(traverse=False)

    def test_uow_committed_on_success(self, test_domain, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            test_domain.process(
                PublishProduct(product_id=str(uuid4()), name="Commit Test")
            )

        records = _access_records(caplog)
        cmd_records = [r for r in records if r.kind == "command"]
        assert len(cmd_records) >= 1
        assert cmd_records[0].uow_outcome == "committed"


class TestUoWRolledBackOnFailure:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Product)
        test_domain.register(ProductPublished)
        test_domain.register(ProductArchived)
        test_domain.register(FailingPublish)
        test_domain.register(FailingPublishHandler)
        test_domain.init(traverse=False)

    def test_uow_rolled_back_on_failure(self, test_domain, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            with pytest.raises(RuntimeError, match="Publish failed"):
                test_domain.process(FailingPublish(product_id=str(uuid4())))

        records = _access_records(caplog)
        assert len(records) >= 1
        assert records[0].uow_outcome == "rolled_back"


class TestNoUoWForQuery:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(ProductSummary)
        test_domain.register(GetProductById)
        test_domain.register(ProductQueryHandler)
        test_domain.init(traverse=False)

    def test_no_uow_for_query(self, test_domain, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            test_domain.dispatch(GetProductById(product_id="prod-1"))

        records = _access_records(caplog)
        assert len(records) >= 1
        assert records[0].uow_outcome == "no_uow"
