"""Most tests reach ``ElementResolver`` through ``Domain.init()``, the path production uses."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.entity import BaseEntity
from protean.core.event import BaseEvent
from protean.core.value_object import BaseValueObject
from protean.fields import (
    HasMany,
    HasOne,
    Identifier,
    Integer,
    Reference,
    String,
    ValueObject,
)
from protean.utils.reflection import declared_fields


class Post(BaseAggregate):
    title: String(max_length=100)


class Comment(BaseEntity):
    body: String(max_length=500)


class Tag(BaseEntity):
    label: String(max_length=50)


class PostPublished(BaseEvent):
    post_id: Identifier()


class PublishPost(BaseCommand):
    post_id: Identifier()


class Email(BaseValueObject):
    address: String(max_length=255)


class TestResolveHasManyStringReference:
    def test_has_many_string_resolves_to_entity_class(self, test_domain):
        class Blog(BaseAggregate):
            title: String(max_length=100)
            comments = HasMany("Comment")

        test_domain.register(Blog)
        test_domain.register(Comment, part_of=Blog)
        test_domain.init(traverse=False)

        assert declared_fields(Blog)["comments"].to_cls is Comment

    def test_has_many_pending_resolutions_cleared_after_init(self, test_domain):
        class Blog(BaseAggregate):
            title: String(max_length=100)
            comments = HasMany("Comment")

        test_domain.register(Blog)
        test_domain.register(Comment, part_of=Blog)
        test_domain.init(traverse=False)

        assert "Comment" not in test_domain._pending_class_resolutions


class TestResolveHasOneStringReference:
    def test_has_one_string_resolves_to_entity_class(self, test_domain):
        class Article(BaseAggregate):
            title: String(max_length=100)
            featured_tag = HasOne("Tag")

        test_domain.register(Article)
        test_domain.register(Tag, part_of=Article)
        test_domain.init(traverse=False)

        assert declared_fields(Article)["featured_tag"].to_cls is Tag


class TestResolveReferenceStringReference:
    def test_reference_string_resolves_to_aggregate_class(self, test_domain):
        class Bookmark(BaseEntity):
            note: String(max_length=200)
            post = Reference("Post")

        test_domain.register(Post)
        test_domain.register(Bookmark, part_of=Post)
        test_domain.init(traverse=False)

        assert declared_fields(Bookmark)["post"].to_cls is Post


class TestResolveValueObjectStringReference:
    def test_value_object_string_resolves_to_vo_class(self, test_domain):
        class Author(BaseAggregate):
            name: String(max_length=100)
            email = ValueObject("Email")

        test_domain.register(Author)
        test_domain.register(Email)
        test_domain.init(traverse=False)

        assert declared_fields(Author)["email"].value_object_cls is Email

    def test_value_object_pending_resolutions_cleared(self, test_domain):
        class Author(BaseAggregate):
            name: String(max_length=100)
            email = ValueObject("Email")

        test_domain.register(Author)
        test_domain.register(Email)
        test_domain.init(traverse=False)

        assert "Email" not in test_domain._pending_class_resolutions


class TestResolveAggregateClsStringReference:
    def test_entity_part_of_string_resolves_to_aggregate(self, test_domain):
        class Reaction(BaseEntity):
            emoji: String(max_length=10)

        test_domain.register(Post)
        test_domain.register(Reaction, part_of="Post")
        test_domain.init(traverse=False)

        assert Reaction.meta_.part_of is Post

    def test_event_part_of_string_resolves_to_aggregate(self, test_domain):
        class PostArchived(BaseEvent):
            post_id: Identifier()

        test_domain.register(Post)
        test_domain.register(PostArchived, part_of="Post")
        test_domain.init(traverse=False)

        assert PostArchived.meta_.part_of is Post

    def test_command_part_of_string_resolves_to_aggregate(self, test_domain):
        class ArchivePost(BaseCommand):
            post_id: Identifier()

        test_domain.register(Post)
        test_domain.register(ArchivePost, part_of="Post")
        test_domain.init(traverse=False)

        assert ArchivePost.meta_.part_of is Post


class TestResolveHandlerAndRepositoryStringReference:
    """Handler and repository factories leave a string ``part_of`` for the resolver."""

    def test_command_handler_part_of_string_resolves_and_derives_stream(
        self, test_domain
    ):
        from protean.core.command_handler import BaseCommandHandler
        from protean.utils.mixins import handle

        class PublishPostCmd(BaseCommand):
            post_id: Identifier()

        class PostCommandHandler(BaseCommandHandler):
            @handle(PublishPostCmd)
            def publish(self, command: PublishPostCmd) -> None:
                pass

        test_domain.register(Post)
        test_domain.register(PublishPostCmd, part_of="Post")
        test_domain.register(PostCommandHandler, part_of="Post")
        test_domain.init(traverse=False)

        assert PostCommandHandler.meta_.part_of is Post

        assert (
            PostCommandHandler.meta_.stream_category
            == f"{Post.meta_.stream_category}:command"
        )

    def test_event_handler_part_of_string_resolves_and_derives_stream(
        self, test_domain
    ):
        from protean.core.event_handler import BaseEventHandler
        from protean.utils.mixins import handle

        class PostWasPublished(BaseEvent):
            post_id: Identifier()

        class PostEventHandler(BaseEventHandler):
            @handle(PostWasPublished)
            def on_published(self, event: PostWasPublished) -> None:
                pass

        test_domain.register(Post)
        test_domain.register(PostWasPublished, part_of="Post")
        test_domain.register(PostEventHandler, part_of="Post")
        test_domain.init(traverse=False)

        assert PostEventHandler.meta_.part_of is Post
        assert PostEventHandler.meta_.stream_category == Post.meta_.stream_category

    def test_string_and_class_part_of_yield_identical_stream_category(
        self, test_domain
    ):
        from protean.core.command_handler import BaseCommandHandler
        from protean.utils.mixins import handle

        class PublishPostCmd(BaseCommand):
            post_id: Identifier()

        class ArchivePostCmd(BaseCommand):
            post_id: Identifier()

        class StringRefHandler(BaseCommandHandler):
            @handle(PublishPostCmd)
            def publish(self, command: PublishPostCmd) -> None:
                pass

        class ClassRefHandler(BaseCommandHandler):
            @handle(ArchivePostCmd)
            def archive(self, command: ArchivePostCmd) -> None:
                pass

        test_domain.register(Post)
        test_domain.register(PublishPostCmd, part_of="Post")
        test_domain.register(ArchivePostCmd, part_of="Post")
        test_domain.register(StringRefHandler, part_of="Post")
        test_domain.register(ClassRefHandler, part_of=Post)
        test_domain.init(traverse=False)

        assert (
            StringRefHandler.meta_.stream_category
            == ClassRefHandler.meta_.stream_category
        )

    def test_event_handler_explicit_stream_category_is_preserved(self, test_domain):
        from protean.core.event_handler import BaseEventHandler
        from protean.utils.mixins import handle

        class PostWasPublished(BaseEvent):
            post_id: Identifier()

        class PostEventHandler(BaseEventHandler):
            @handle(PostWasPublished)
            def on_published(self, event: PostWasPublished) -> None:
                pass

        test_domain.register(Post)
        test_domain.register(PostWasPublished, part_of="Post")
        test_domain.register(
            PostEventHandler, part_of="Post", stream_category="custom-stream"
        )
        test_domain.init(traverse=False)

        assert PostEventHandler.meta_.part_of is Post
        assert PostEventHandler.meta_.stream_category == "test::custom-stream"

    def test_repository_part_of_string_resolves_to_aggregate(self, test_domain):
        from protean.core.repository import BaseRepository

        class PostRepository(BaseRepository):
            pass

        test_domain.register(Post)
        test_domain.register(PostRepository, part_of="Post")
        test_domain.init(traverse=False)

        assert PostRepository.meta_.part_of is Post

    def test_repository_string_part_of_to_non_aggregate_is_rejected(self, test_domain):
        from protean.core.repository import BaseRepository
        from protean.exceptions import ConfigurationError

        class PostRepository(BaseRepository):
            pass

        # The resolver matches the string only against registered aggregates,
        # so the entity name stays unresolved.
        test_domain.register(Post)
        test_domain.register(Comment, part_of=Post)
        test_domain.register(PostRepository, part_of="Comment")

        with pytest.raises(ConfigurationError):
            test_domain.init(traverse=False)


class TestUnresolvedReferencesRemainPending:
    @pytest.mark.no_test_domain
    def test_unresolved_has_many_stays_pending(self):
        from protean.domain import Domain

        domain = Domain(__name__, "Tests")

        class Catalog(BaseAggregate):
            name: String(max_length=100)
            items = HasMany("CatalogItem")

        domain.register(Catalog)

        # ``init()`` would also validate, so the test calls the resolver alone.
        domain._resolver.resolve_references()

        assert "CatalogItem" in domain._pending_class_resolutions


class TestAssignAggregateClusterToAggregate:
    def test_aggregate_is_its_own_cluster(self, test_domain):
        test_domain.register(Post)
        test_domain.init(traverse=False)

        assert Post.meta_.aggregate_cluster is Post


class TestAssignAggregateClusterToEntity:
    def test_direct_child_entity_gets_aggregate_cluster(self, test_domain):
        test_domain.register(Post)
        test_domain.register(Comment, part_of=Post)
        test_domain.init(traverse=False)

        assert Comment.meta_.aggregate_cluster is Post

    def test_nested_entity_gets_root_aggregate_cluster(self, test_domain):
        class Order(BaseAggregate):
            ref: String(max_length=50)

        class LineItem(BaseEntity):
            sku: String(max_length=50)

        class Discount(BaseEntity):
            percent: Integer()

        test_domain.register(Order)
        test_domain.register(LineItem, part_of=Order)
        test_domain.register(Discount, part_of=LineItem)
        test_domain.init(traverse=False)

        assert LineItem.meta_.aggregate_cluster is Order
        assert Discount.meta_.aggregate_cluster is Order


class TestAssignAggregateClusterToEvent:
    def test_event_gets_aggregate_cluster(self, test_domain):
        test_domain.register(Post)
        test_domain.register(PostPublished, part_of=Post)
        test_domain.init(traverse=False)

        assert PostPublished.meta_.aggregate_cluster is Post


class TestAssignAggregateClusterToCommand:
    def test_command_gets_aggregate_cluster(self, test_domain):
        test_domain.register(Post)
        test_domain.register(PublishPost, part_of=Post)
        test_domain.init(traverse=False)

        assert PublishPost.meta_.aggregate_cluster is Post


class TestAssignAggregateClusterToProcessManager:
    def test_process_manager_is_its_own_cluster(self, test_domain):
        from protean.core.process_manager import BaseProcessManager
        from protean.utils.mixins import handle

        class PaymentReceived(BaseEvent):
            order_id: Identifier()

        class FulfillmentPM(BaseProcessManager):
            @handle(PaymentReceived, start=True, correlate="order_id")
            def on_payment(self, event: PaymentReceived) -> None:
                pass

        test_domain.register(Post)
        test_domain.register(PaymentReceived, part_of=Post)
        test_domain.register(FulfillmentPM)
        test_domain.init(traverse=False)

        assert FulfillmentPM.meta_.aggregate_cluster is FulfillmentPM


class TestSetAggregateClusterOptions:
    def test_entity_and_aggregate_share_default_provider(self, test_domain):
        test_domain.register(Post)
        test_domain.register(Comment, part_of=Post)
        test_domain.init(traverse=False)

        assert Post.meta_.database == "default"
        assert Comment.meta_.database == "default"

    def test_entity_provider_set_by_propagation_when_missing(self, test_domain):
        class Warehouse(BaseAggregate):
            name: String(max_length=100)

        class Shelf(BaseEntity):
            label: String(max_length=50)

        test_domain.register(Warehouse)
        test_domain.register(Shelf, part_of=Warehouse)

        # The test removes the attribute by hand to reproduce an entity that has
        # no provider when propagation runs.
        if hasattr(Shelf.meta_, "database"):
            delattr(Shelf.meta_, "database")

        test_domain.init(traverse=False)

        assert Shelf.meta_.database == Warehouse.meta_.database

    def test_entity_registered_with_matching_provider_passes_validation(
        self, test_domain
    ):
        class Warehouse(BaseAggregate):
            name: String(max_length=100)

        class Shelf(BaseEntity):
            label: String(max_length=50)

        test_domain.register(Warehouse, database="custom_db")
        test_domain.register(Shelf, part_of=Warehouse, database="custom_db")
        test_domain.init(traverse=False)

        assert Warehouse.meta_.database == "custom_db"
        assert Shelf.meta_.database == "custom_db"


class TestMultipleResolutionsInSinglePass:
    def test_multiple_association_types_resolved_together(self, test_domain):
        class Store(BaseAggregate):
            name: String(max_length=100)
            products = HasMany("Product")
            manager = HasOne("Manager")

        class Product(BaseEntity):
            name: String(max_length=100)

        class Manager(BaseEntity):
            name: String(max_length=100)

        test_domain.register(Store)
        test_domain.register(Product, part_of=Store)
        test_domain.register(Manager, part_of=Store)
        test_domain.init(traverse=False)

        assert declared_fields(Store)["products"].to_cls is Product
        assert declared_fields(Store)["manager"].to_cls is Manager
        assert "Product" not in test_domain._pending_class_resolutions
        assert "Manager" not in test_domain._pending_class_resolutions


class TestMixedResolution:
    def test_association_and_value_object_resolved_together(self, test_domain):
        class Contact(BaseAggregate):
            name: String(max_length=100)
            email = ValueObject("Email")
            notes = HasMany("Note")

        class Note(BaseEntity):
            text: String(max_length=500)

        test_domain.register(Contact)
        test_domain.register(Email)
        test_domain.register(Note, part_of=Contact)
        test_domain.init(traverse=False)

        assert declared_fields(Contact)["email"].value_object_cls is Email
        assert declared_fields(Contact)["notes"].to_cls is Note


class TestFullResolverPipeline:
    def test_full_pipeline_resolves_and_assigns_cluster(self, test_domain):
        class Company(BaseAggregate):
            name: String(max_length=100)
            employees = HasMany("Employee")

        class Employee(BaseEntity):
            name: String(max_length=100)

        class HireEmployee(BaseCommand):
            employee_name: String(max_length=100)

        class EmployeeHired(BaseEvent):
            employee_name: String(max_length=100)

        test_domain.register(Company)
        test_domain.register(Employee, part_of=Company)
        test_domain.register(HireEmployee, part_of=Company)
        test_domain.register(EmployeeHired, part_of=Company)
        test_domain.init(traverse=False)

        assert declared_fields(Company)["employees"].to_cls is Employee

        assert Company.meta_.aggregate_cluster is Company
        assert Employee.meta_.aggregate_cluster is Company
        assert HireEmployee.meta_.aggregate_cluster is Company
        assert EmployeeHired.meta_.aggregate_cluster is Company

        assert Employee.meta_.database == Company.meta_.database
