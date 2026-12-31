"""Most tests reach ``ElementResolver`` through ``Domain.init()``, the path production uses."""

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Entity,
    Event,
    EventHandler,
    ProcessManager,
    Repository,
    ValueObject,
)
from protean.domain import Domain
from protean.exceptions import ConfigurationError
from protean.fields import field
from protean.fields.association import _HasMany, _Reference
from protean.fields.embedded import embedded_value_object_cls
from protean.utils.mixins import handle
from protean.utils.reflection import declared_fields


class Post(Aggregate):
    title: str | None = field(max_length=100, default=None)


class Comment(Entity, part_of=Post):
    body: str | None = field(max_length=500, default=None)


class PostPublished(Event, part_of=Post):
    post_id: str | None = None


class PublishPost(Command, part_of=Post):
    post_id: str | None = None


class Email(ValueObject):
    address: str | None = field(max_length=255, default=None)


class Blog(Aggregate):
    title: str | None = field(max_length=100, default=None)
    comments: list["BlogComment"] = field(default_factory=list)


class BlogComment(Entity, part_of=Blog):
    body: str | None = field(max_length=500, default=None)


class Article(Aggregate):
    title: str | None = field(max_length=100, default=None)
    featured_tag: "Tag | None" = None


class Tag(Entity, part_of=Article):
    label: str | None = field(max_length=50, default=None)


class Bookmark(Entity, part_of=Post):
    note: str | None = field(max_length=200, default=None)
    post = _Reference("Post")


class Author(Aggregate):
    name: str | None = field(max_length=100, default=None)
    email: "Email | None" = None


class Reaction(Entity, part_of="Post"):
    emoji: str | None = field(max_length=10, default=None)


class PostArchived(Event, part_of="Post"):
    post_id: str | None = None


class ArchivePost(Command, part_of="Post"):
    post_id: str | None = None


class PublishPostCmd(Command, part_of="Post"):
    post_id: str | None = None


class PostCommandHandler(CommandHandler, part_of="Post"):
    @handle(PublishPostCmd)
    def publish(self, command: PublishPostCmd) -> None:
        pass


class PostWasPublished(Event, part_of="Post"):
    post_id: str | None = None


class PostEventHandler(EventHandler, part_of="Post"):
    @handle(PostWasPublished)
    def on_published(self, event: PostWasPublished) -> None:
        pass


class PostEventHandlerWithStreamCategory(
    EventHandler, part_of="Post", stream_category="custom-stream"
):
    @handle(PostWasPublished)
    def on_published(self, event: PostWasPublished) -> None:
        pass


class ArchivePostCmd(Command, part_of="Post"):
    post_id: str | None = None


class StringRefHandler(CommandHandler, part_of="Post"):
    @handle(PublishPostCmd)
    def publish(self, command: PublishPostCmd) -> None:
        pass


class ClassRefHandler(CommandHandler, part_of=Post):
    @handle(ArchivePostCmd)
    def archive(self, command: ArchivePostCmd) -> None:
        pass


class PostRepository(Repository, part_of="Post"):
    pass


class CommentRepository(Repository, part_of="Comment"):
    pass


class Catalog(Aggregate):
    name: str | None = field(max_length=100, default=None)
    items = _HasMany("CatalogItem")


class Order(Aggregate):
    ref: str | None = field(max_length=50, default=None)


class LineItem(Entity, part_of=Order):
    sku: str | None = field(max_length=50, default=None)


class Discount(Entity, part_of=LineItem):
    percent: int | None = None


class PaymentReceived(Event, part_of=Post):
    order_id: str | None = None


class FulfillmentPM(ProcessManager):
    @handle(PaymentReceived, start=True, correlate="order_id")
    def on_payment(self, event: PaymentReceived) -> None:
        pass


class Warehouse(Aggregate, database="custom_db"):
    name: str | None = field(max_length=100, default=None)


class Shelf(Entity, part_of=Warehouse):
    label: str | None = field(max_length=50, default=None)


class Store(Aggregate):
    name: str | None = field(max_length=100, default=None)
    products: list["Product"] = field(default_factory=list)
    manager: "Manager | None" = None


class Product(Entity, part_of=Store):
    name: str | None = field(max_length=100, default=None)


class Manager(Entity, part_of=Store):
    name: str | None = field(max_length=100, default=None)


class Contact(Aggregate):
    name: str | None = field(max_length=100, default=None)
    email: "Email | None" = None
    notes: list["Note"] = field(default_factory=list)


class Note(Entity, part_of=Contact):
    text: str | None = field(max_length=500, default=None)


class Company(Aggregate):
    name: str | None = field(max_length=100, default=None)
    employees: list["Employee"] = field(default_factory=list)


class Employee(Entity, part_of=Company):
    name: str | None = field(max_length=100, default=None)


class HireEmployee(Command, part_of=Company):
    employee_name: str | None = field(max_length=100, default=None)


class EmployeeHired(Event, part_of=Company):
    employee_name: str | None = field(max_length=100, default=None)


class TestResolveHasManyStringReference:
    def test_has_many_string_resolves_to_entity_class(self, test_domain):
        test_domain.register(Blog)
        test_domain.register(BlogComment)
        test_domain.init(traverse=False)

        assert declared_fields(Blog)["comments"].to_cls is BlogComment

    def test_has_many_pending_resolutions_cleared_after_init(self, test_domain):
        test_domain.register(Blog)
        test_domain.register(BlogComment)
        test_domain.init(traverse=False)

        assert "BlogComment" not in test_domain._pending_class_resolutions


class TestResolveHasOneStringReference:
    def test_has_one_string_resolves_to_entity_class(self, test_domain):
        test_domain.register(Article)
        test_domain.register(Tag)
        test_domain.init(traverse=False)

        assert declared_fields(Article)["featured_tag"].to_cls is Tag


class TestResolveReferenceStringReference:
    def test_reference_string_resolves_to_aggregate_class(self, test_domain):
        test_domain.register(Post)
        test_domain.register(Bookmark)
        test_domain.init(traverse=False)

        assert declared_fields(Bookmark)["post"].to_cls is Post


class TestResolveValueObjectStringReference:
    def test_value_object_string_resolves_to_vo_class(self, test_domain):
        test_domain.register(Author)
        test_domain.register(Email)
        test_domain.init(traverse=False)

        assert embedded_value_object_cls(declared_fields(Author)["email"]) is Email

    def test_value_object_pending_resolutions_cleared(self, test_domain):
        test_domain.register(Author)
        test_domain.register(Email)
        test_domain.init(traverse=False)

        assert "Email" not in test_domain._pending_class_resolutions


class TestResolveAggregateClsStringReference:
    def test_entity_part_of_string_resolves_to_aggregate(self, test_domain):
        test_domain.register(Post)
        test_domain.register(Reaction)
        test_domain.init(traverse=False)

        assert Reaction.meta_.part_of is Post

    def test_event_part_of_string_resolves_to_aggregate(self, test_domain):
        test_domain.register(Post)
        test_domain.register(PostArchived)
        test_domain.init(traverse=False)

        assert PostArchived.meta_.part_of is Post

    def test_command_part_of_string_resolves_to_aggregate(self, test_domain):
        test_domain.register(Post)
        test_domain.register(ArchivePost)
        test_domain.init(traverse=False)

        assert ArchivePost.meta_.part_of is Post


class TestResolveHandlerAndRepositoryStringReference:
    """Handler and repository factories leave a string ``part_of`` for the resolver."""

    def test_command_handler_part_of_string_resolves_and_derives_stream(
        self, test_domain
    ):
        test_domain.register(Post)
        test_domain.register(PublishPostCmd)
        test_domain.register(PostCommandHandler)
        test_domain.init(traverse=False)

        assert PostCommandHandler.meta_.part_of is Post

        assert (
            PostCommandHandler.meta_.stream_category
            == f"{Post.meta_.stream_category}:command"
        )

    def test_event_handler_part_of_string_resolves_and_derives_stream(
        self, test_domain
    ):
        test_domain.register(Post)
        test_domain.register(PostWasPublished)
        test_domain.register(PostEventHandler)
        test_domain.init(traverse=False)

        assert PostEventHandler.meta_.part_of is Post
        assert PostEventHandler.meta_.stream_category == Post.meta_.stream_category

    def test_string_and_class_part_of_yield_identical_stream_category(
        self, test_domain
    ):
        test_domain.register(Post)
        test_domain.register(PublishPostCmd)
        test_domain.register(ArchivePostCmd)
        test_domain.register(StringRefHandler)
        test_domain.register(ClassRefHandler)
        test_domain.init(traverse=False)

        assert (
            StringRefHandler.meta_.stream_category
            == ClassRefHandler.meta_.stream_category
        )

    def test_event_handler_explicit_stream_category_is_preserved(self, test_domain):
        test_domain.register(Post)
        test_domain.register(PostWasPublished)
        test_domain.register(PostEventHandlerWithStreamCategory)
        test_domain.init(traverse=False)

        assert PostEventHandlerWithStreamCategory.meta_.part_of is Post
        assert (
            PostEventHandlerWithStreamCategory.meta_.stream_category
            == "test::custom-stream"
        )

    def test_repository_part_of_string_resolves_to_aggregate(self, test_domain):
        test_domain.register(Post)
        test_domain.register(PostRepository)
        test_domain.init(traverse=False)

        assert PostRepository.meta_.part_of is Post

    def test_repository_string_part_of_to_non_aggregate_is_rejected(self, test_domain):
        # The resolver matches the string only against registered aggregates,
        # so the entity name stays unresolved.
        test_domain.register(Post)
        test_domain.register(Comment)
        test_domain.register(CommentRepository)

        with pytest.raises(ConfigurationError):
            test_domain.init(traverse=False)


class TestUnresolvedReferencesRemainPending:
    @pytest.mark.no_test_domain
    def test_unresolved_has_many_stays_pending(self):
        domain = Domain(__name__, "Tests")
        try:
            domain.register(Catalog)

            # ``init()`` would also validate, so the test calls the resolver alone.
            domain._resolver.resolve_references()

            assert "CatalogItem" in domain._pending_class_resolutions
        finally:
            domain.close()


class TestAssignAggregateClusterToAggregate:
    def test_aggregate_is_its_own_cluster(self, test_domain):
        test_domain.register(Post)
        test_domain.init(traverse=False)

        assert Post.meta_.aggregate_cluster is Post


class TestAssignAggregateClusterToEntity:
    def test_direct_child_entity_gets_aggregate_cluster(self, test_domain):
        test_domain.register(Post)
        test_domain.register(Comment)
        test_domain.init(traverse=False)

        assert Comment.meta_.aggregate_cluster is Post

    def test_nested_entity_gets_root_aggregate_cluster(self, test_domain):
        test_domain.register(Order)
        test_domain.register(LineItem)
        test_domain.register(Discount)
        test_domain.init(traverse=False)

        assert LineItem.meta_.aggregate_cluster is Order
        assert Discount.meta_.aggregate_cluster is Order


class TestAssignAggregateClusterToEvent:
    def test_event_gets_aggregate_cluster(self, test_domain):
        test_domain.register(Post)
        test_domain.register(PostPublished)
        test_domain.init(traverse=False)

        assert PostPublished.meta_.aggregate_cluster is Post


class TestAssignAggregateClusterToCommand:
    def test_command_gets_aggregate_cluster(self, test_domain):
        test_domain.register(Post)
        test_domain.register(PublishPost)
        test_domain.init(traverse=False)

        assert PublishPost.meta_.aggregate_cluster is Post


class TestAssignAggregateClusterToProcessManager:
    def test_process_manager_is_its_own_cluster(self, test_domain):
        test_domain.register(Post)
        test_domain.register(PaymentReceived)
        test_domain.register(FulfillmentPM)
        test_domain.init(traverse=False)

        assert FulfillmentPM.meta_.aggregate_cluster is FulfillmentPM


class TestSetAggregateClusterOptions:
    def test_entity_and_aggregate_share_default_provider(self, test_domain):
        test_domain.register(Post)
        test_domain.register(Comment)
        test_domain.init(traverse=False)

        assert Post.meta_.database == "default"
        assert Comment.meta_.database == "default"

    def test_entity_takes_the_database_of_its_aggregate(self, test_domain):
        test_domain.register(Warehouse)
        test_domain.register(Shelf)
        test_domain.init(traverse=False)

        assert Warehouse.meta_.database == "custom_db"
        assert Shelf.meta_.database == "custom_db"


class TestMultipleResolutionsInSinglePass:
    def test_multiple_association_types_resolved_together(self, test_domain):
        test_domain.register(Store)
        test_domain.register(Product)
        test_domain.register(Manager)
        test_domain.init(traverse=False)

        assert declared_fields(Store)["products"].to_cls is Product
        assert declared_fields(Store)["manager"].to_cls is Manager
        assert "Product" not in test_domain._pending_class_resolutions
        assert "Manager" not in test_domain._pending_class_resolutions


class TestMixedResolution:
    def test_association_and_value_object_resolved_together(self, test_domain):
        test_domain.register(Contact)
        test_domain.register(Email)
        test_domain.register(Note)
        test_domain.init(traverse=False)

        assert embedded_value_object_cls(declared_fields(Contact)["email"]) is Email
        assert declared_fields(Contact)["notes"].to_cls is Note


class TestFullResolverPipeline:
    def test_full_pipeline_resolves_and_assigns_cluster(self, test_domain):
        test_domain.register(Company)
        test_domain.register(Employee)
        test_domain.register(HireEmployee)
        test_domain.register(EmployeeHired)
        test_domain.init(traverse=False)

        assert declared_fields(Company)["employees"].to_cls is Employee

        assert Company.meta_.aggregate_cluster is Company
        assert Employee.meta_.aggregate_cluster is Company
        assert HireEmployee.meta_.aggregate_cluster is Company
        assert EmployeeHired.meta_.aggregate_cluster is Company

        assert Employee.meta_.database == Company.meta_.database
