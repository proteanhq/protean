import pytest

from protean import Aggregate, Entity
from protean.exceptions import NotSupportedError, ValidationError
from protean.fields import FieldSpec, field
from protean.fields.association import _HasOne
from protean.utils.globals import current_domain


class Blog(Aggregate):
    title: str = field(max_length=100)
    meta: "BlogMeta | None" = None
    posts: list["BlogPost"] = field(default_factory=list)


class BlogMeta(Entity, part_of=Blog):
    description: str | None = field(max_length=500, default=None)


class BlogPost(Entity, part_of=Blog):
    content: str = field(max_length=1000)
    likes: int = 0


def _load_alone(child):
    """Load the row of a saved child, with no parent object."""
    return current_domain.repository_for(type(child))._dao.get(child.id)


class TestAssociationDelete:
    def test_delete_association_raises_not_supported(self, test_domain):
        test_domain.register(Blog)
        test_domain.register(BlogMeta)
        test_domain.register(BlogPost)
        test_domain.init(traverse=False)

        blog = Blog(title="My Blog")
        with pytest.raises(NotSupportedError):
            del blog.meta


class TestAssociationProperties:
    def test_has_changed_property(self):
        assoc = _HasOne("SomeEntity")
        assoc.change = None
        assert assoc.has_changed is False
        assoc.change = "ADDED"
        assert assoc.has_changed is True

    def test_clone_returns_self(self):
        assoc = _HasOne("SomeEntity")
        cloned = assoc._clone()
        assert cloned is assoc


class TestHasOneSetEdgeCases:
    def test_has_one_set_same_unsaved_entity_keeps_added(self, test_domain):
        test_domain.register(Blog)
        test_domain.register(BlogMeta)
        test_domain.register(BlogPost)
        test_domain.init(traverse=False)

        meta = BlogMeta(description="About blog")
        blog = Blog(title="My Blog", meta=meta)
        assert blog._temp_cache["meta"].change == "ADDED"

        blog.meta = meta

        assert blog._temp_cache["meta"].change == "ADDED"
        assert blog._temp_cache["meta"].old_value is None

    def test_has_one_set_same_stored_unchanged_entity_no_change(self, test_domain):
        test_domain.register(Blog)
        test_domain.register(BlogMeta)
        test_domain.register(BlogPost)
        test_domain.init(traverse=False)

        meta = BlogMeta(description="About blog")
        blog = Blog(title="My Blog", meta=meta)
        current_domain.repository_for(Blog).add(blog)

        blog.meta = meta

        assert meta.state_.is_changed is False
        assert blog._temp_cache["meta"].change is None
        assert blog._temp_cache["meta"].old_value is None

    def test_has_one_set_stored_entity_with_another_link_relinks_it(self, test_domain):
        test_domain.register(Blog)
        test_domain.register(BlogMeta)
        test_domain.register(BlogPost)
        test_domain.init(traverse=False)

        meta = BlogMeta(description="About blog")
        first = Blog(title="First Blog", meta=meta)
        current_domain.repository_for(Blog).add(first)
        meta = _load_alone(meta)
        assert meta.blog_id == first.id

        second = Blog(title="Second Blog")
        second.meta = meta

        assert meta.blog_id == second.id
        assert meta.blog is second
        assert meta.state_.is_changed is True

    def test_has_one_set_stored_entity_with_the_link_of_the_parent_stays_unchanged(
        self, test_domain
    ):
        test_domain.register(Blog)
        test_domain.register(BlogMeta)
        test_domain.register(BlogPost)
        test_domain.init(traverse=False)

        meta = BlogMeta(description="About blog")
        repository = current_domain.repository_for(Blog)
        blog = repository.get(repository.add(Blog(title="My Blog", meta=meta)).id)
        meta = _load_alone(meta)

        blog.meta = meta

        assert meta.blog_id == blog.id
        assert meta.blog is blog
        assert meta.state_.is_changed is False

    def test_has_one_set_updated_entity(self, test_domain):
        test_domain.register(Blog)
        test_domain.register(BlogMeta)
        test_domain.register(BlogPost)
        test_domain.init(traverse=False)

        meta = BlogMeta(description="About blog")
        blog = Blog(title="My Blog", meta=meta)

        current_domain.repository_for(Blog).add(blog)
        meta.description = "Edited"
        assert meta.state_.is_changed is True

        blog.meta = meta
        cache = blog._temp_cache.get("meta")
        assert cache is not None
        assert cache.change == "UPDATED"


class TestHasManyRemoveEdgeCases:
    def test_remove_wrong_type_raises(self, test_domain):
        """Removing an object of another class raises ValueError."""
        test_domain.register(Blog)
        test_domain.register(BlogMeta)
        test_domain.register(BlogPost)
        test_domain.init(traverse=False)

        blog = Blog(title="My Blog")
        post = BlogPost(content="Hello world")
        blog.posts.append(post)

        with pytest.raises(ValueError, match="is not in `Blog.posts`"):
            blog.posts.remove(BlogMeta(description="Wrong type"))

    def test_removing_an_unsaved_added_child_forgets_it(self, blog_domain):
        post = BlogPost(content="Hello")
        blog = Blog(title="My Blog", posts=[post])

        blog.posts.remove(post)

        cache = blog._temp_cache["posts"]
        assert cache.added == {}
        assert cache.removed == {}
        assert blog.posts == []

    def test_removing_a_re_added_stored_child_keeps_it_removed(self, blog_domain):
        post = BlogPost(content="Hello")
        blog = Blog(title="My Blog", posts=[post])
        current_domain.repository_for(Blog).add(blog)

        blog.posts.remove(post)
        blog.posts.append(post)
        assert blog._temp_cache["posts"].added == {}
        assert blog._temp_cache["posts"].removed == {}

        blog.posts.remove(post)

        cache = blog._temp_cache["posts"]
        assert cache.added == {}
        assert cache.removed == {post.id: post}
        assert blog.posts == []

    def test_removing_an_added_stored_child_records_it_removed(self, blog_domain):
        post = BlogPost(content="Hello")
        first = Blog(title="First Blog", posts=[post])
        current_domain.repository_for(Blog).add(first)
        post = _load_alone(post)
        blog = Blog(title="My Blog")
        blog.posts.append(post)
        assert blog._temp_cache["posts"].removed == {}

        blog.posts.remove(post)

        cache = blog._temp_cache["posts"]
        assert cache.added == {}
        assert cache.removed == {post.id: post}

    def test_removing_by_an_unsaved_copy_records_the_added_stored_child(
        self, blog_domain
    ):
        post = BlogPost(content="Hello")
        first = Blog(title="First Blog", posts=[post])
        current_domain.repository_for(Blog).add(first)
        post = _load_alone(post)
        blog = Blog(title="My Blog")
        blog.posts.append(post)

        blog.posts.remove(BlogPost(id=post.id, content="Copy"))

        cache = blog._temp_cache["posts"]
        assert cache.added == {}
        assert cache.removed == {post.id: post}
        assert cache.removed[post.id] is post

    def test_removing_an_edited_stored_child_drops_its_update(self, blog_domain):
        post = BlogPost(content="Hello")
        blog = Blog(title="My Blog", posts=[post])
        current_domain.repository_for(Blog).add(blog)
        post.content = "Edited"
        blog.posts.remove(post)
        blog.posts.append(post)
        assert post.id in blog._temp_cache["posts"].updated

        blog.posts.remove(post)

        cache = blog._temp_cache["posts"]
        assert cache.updated == {}
        assert cache.removed == {post.id: post}


class Library(Aggregate):
    name: str | None = field(max_length=50, default=None)
    librarian: "Librarian | None" = None


class Librarian(Entity, part_of=Library):
    name: str | None = field(max_length=50, default=None)
    desk: "Desk | None" = None


class Desk(Entity, part_of=Librarian):
    floor: int | None = None


@pytest.fixture
def blog_domain(test_domain):
    test_domain.register(Blog)
    test_domain.register(BlogMeta)
    test_domain.register(BlogPost)
    test_domain.init(traverse=False)


@pytest.fixture
def library_domain(test_domain):
    test_domain.register(Library)
    test_domain.register(Librarian)
    test_domain.register(Desk)
    test_domain.init(traverse=False)


class TestHasOneSetContract:
    def test_from_dict_builds_the_target_entity(self, blog_domain):
        blog = Blog.from_dict(
            {"title": "My Blog", "meta": {"description": "About blog"}}
        )

        assert isinstance(blog.meta, BlogMeta)
        assert blog.meta.description == "About blog"

    def test_first_assignment_is_recorded_as_added_and_linked(self, blog_domain):
        blog = Blog(title="My Blog")
        meta = BlogMeta(description="About blog")
        blog.meta = meta

        assert blog._temp_cache["meta"].change == "ADDED"
        assert meta.blog_id == blog.id

    def test_replacing_a_stored_child_records_updated_with_the_old_child(
        self, blog_domain
    ):
        old = BlogMeta(description="Old")
        blog = Blog(title="My Blog", meta=old)
        current_domain.repository_for(Blog).add(blog)
        blog.meta = BlogMeta(description="New")

        cache = blog._temp_cache["meta"]
        assert cache.change == "UPDATED"
        assert cache.old_value is old

    def test_assigning_none_to_a_stored_child_records_deleted_with_the_old_child(
        self, blog_domain
    ):
        old = BlogMeta(description="Old")
        blog = Blog(title="My Blog", meta=old)
        current_domain.repository_for(Blog).add(blog)
        blog.meta = None

        cache = blog._temp_cache["meta"]
        assert cache.change == "DELETED"
        assert cache.old_value is old

    def test_replacing_an_unsaved_child_records_added_with_no_old_child(
        self, blog_domain
    ):
        blog = Blog(title="My Blog", meta=BlogMeta(description="Old"))
        new = BlogMeta(description="New")
        blog.meta = new

        cache = blog._temp_cache["meta"]
        assert cache.change == "ADDED"
        assert cache.old_value is None
        assert blog.meta is new

    def test_assigning_none_to_an_unsaved_child_records_no_change(self, blog_domain):
        blog = Blog(title="My Blog", meta=BlogMeta(description="Old"))
        blog.meta = None

        cache = blog._temp_cache["meta"]
        assert cache.change is None
        assert cache.old_value is None
        assert blog.meta is None

    def test_a_second_replacement_keeps_the_stored_old_child(self, blog_domain):
        stored = BlogMeta(description="Stored")
        blog = Blog(title="My Blog", meta=stored)
        current_domain.repository_for(Blog).add(blog)
        blog.meta = BlogMeta(description="Unsaved")
        latest = BlogMeta(description="Latest")
        blog.meta = latest

        cache = blog._temp_cache["meta"]
        assert cache.change == "UPDATED"
        assert cache.old_value is stored
        assert blog.meta is latest

    def test_none_after_replacing_a_stored_child_deletes_the_stored_child(
        self, blog_domain
    ):
        stored = BlogMeta(description="Stored")
        blog = Blog(title="My Blog", meta=stored)
        current_domain.repository_for(Blog).add(blog)
        blog.meta = BlogMeta(description="Unsaved")
        blog.meta = None

        cache = blog._temp_cache["meta"]
        assert cache.change == "DELETED"
        assert cache.old_value is stored

    def test_assigning_the_stored_child_back_records_no_delete(self, blog_domain):
        stored = BlogMeta(description="Stored")
        blog = Blog(title="My Blog", meta=stored)
        current_domain.repository_for(Blog).add(blog)
        blog.meta = BlogMeta(description="Unsaved")
        blog.meta = stored

        cache = blog._temp_cache["meta"]
        assert cache.change is None
        assert cache.old_value is None
        assert blog.meta is stored

    def test_removing_a_child_keeps_the_entities_linked_under_it(self, library_domain):
        desk = Desk(floor=2)
        first = Library(name="First", librarian=Librarian(name="Ann", desk=desk))
        current_domain.repository_for(Library).add(first)
        desk = _load_alone(desk)
        librarian = Librarian(name="Jane", desk=desk)
        library = Library(name="City", librarian=librarian)

        library.librarian = None

        assert librarian.desk is desk
        assert library._temp_cache["librarian"].change is None

    def test_removing_a_stored_child_records_it_for_delete_with_its_entities(
        self, library_domain
    ):
        desk = Desk(floor=2)
        librarian = Librarian(name="Jane", desk=desk)
        library = Library(name="City", librarian=librarian)

        current_domain.repository_for(Library).add(library)

        library.librarian = None

        cache = library._temp_cache["librarian"]
        assert cache.change == "DELETED"
        assert cache.old_value is librarian
        assert cache.old_value.desk is desk


class TestHasManyAddContract:
    def test_new_items_are_recorded_as_added_and_linked(self, blog_domain):
        blog = Blog(title="My Blog")
        post = BlogPost(content="Hello")
        blog.posts.append(post)

        assert blog._temp_cache["posts"].added == {post.id: post}
        assert post.blog_id == blog.id

    def test_wrong_type_raises(self, blog_domain):
        blog = Blog(title="My Blog")

        with pytest.raises(ValidationError, match="not of type"):
            blog.posts.append(BlogMeta(description="Wrong type"))


class Ledger(Aggregate):
    id = FieldSpec(str, field_kind="auto", identifier=True, default=None)
    entries: list["LedgerEntry"] = field(default_factory=list)


class LedgerEntry(Entity, part_of=Ledger):
    pass


class TestReferenceSetContract:
    def test_an_unsaved_target_raises(self, test_domain):
        test_domain.register(Ledger)
        test_domain.register(LedgerEntry)
        test_domain.init(traverse=False)

        ledger = Ledger()
        entry = LedgerEntry()

        with pytest.raises(ValueError, match="must be saved before being referenced"):
            entry.ledger = ledger
