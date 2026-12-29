from protean import Aggregate, Entity
from protean.fields import field
from protean.utils import _fully_qualified_name


class Post(Aggregate):
    name: str | None = field(max_length=50, default=None)


class Comment(Entity, part_of=Post):
    content: str | None = field(max_length=500, default=None)


class FooBar(Entity, part_of="foo"):
    foo: str | None = field(max_length=50, default=None)


class TestEntityRegistration:
    def test_manual_registration_of_entity(self, test_domain):
        test_domain.register(Post)
        test_domain.register(Comment)

        assert _fully_qualified_name(Comment) in test_domain.registry.entities
        assert Comment.meta_.part_of == Post

    def test_setting_part_of_in_the_class_statement(self, test_domain):
        test_domain.register(Post)
        test_domain.register(Comment)

        assert Comment.meta_.part_of == Post

    def test_setting_part_of_in_the_class_statement_with_parameters(self, test_domain):
        test_domain.register(Post)
        test_domain.register(Comment)

        assert Comment.meta_.part_of == Post

    def test_register_entity_against_a_dummy_aggregate(self, test_domain):
        # The registration succeeds, and the domain fails later when it resolves the aggregate.
        test_domain.register(FooBar)

        assert FooBar.meta_.part_of == "foo"
