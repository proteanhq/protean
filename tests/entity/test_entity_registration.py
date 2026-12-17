from protean import Aggregate, Entity
from protean.fields import String
from protean.utils import _fully_qualified_name


class TestEntityRegistration:
    def test_manual_registration_of_entity(self, test_domain):
        class Post(Aggregate):
            name: String(max_length=50)

        class Comment(Entity, part_of=Post):
            content: String(max_length=500)

        test_domain.register(Post)
        test_domain.register(Comment)

        assert _fully_qualified_name(Comment) in test_domain.registry.entities
        assert Comment.meta_.part_of == Post

    def test_setting_provider_in_decorator_based_registration(self, test_domain):
        class Post(Aggregate):
            name: String(max_length=50)

        test_domain.register(Post)

        class Comment(Entity, part_of=Post):
            content: String(max_length=500)

        test_domain.register(Comment)

        assert Comment.meta_.part_of == Post

    def test_setting_provider_in_decorator_based_registration_with_parameters(
        self, test_domain
    ):
        class Post(Aggregate):
            name: String(max_length=50)

        test_domain.register(Post)

        class Comment(Entity, part_of=Post):
            content: String(max_length=500)

        test_domain.register(Comment)

        assert Comment.meta_.part_of == Post

    def test_register_entity_against_a_dummy_aggregate(self, test_domain):
        # The registration succeeds, and the domain fails later when it resolves the aggregate.
        from protean.fields import String

        class FooBar(Entity, part_of="foo"):
            foo: String(max_length=50)

        test_domain.register(FooBar)

        assert FooBar.meta_.part_of == "foo"
