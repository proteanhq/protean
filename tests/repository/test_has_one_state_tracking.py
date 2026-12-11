import pytest

from protean.utils.globals import current_domain

from .child_entities import Comment, Post, PostMeta


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Post)
    test_domain.register(PostMeta, part_of=Post)
    test_domain.register(Comment, part_of=Post)
    test_domain.init(traverse=False)


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestHasOneUpdateStateTracking:
    @pytest.fixture
    def post_with_meta(self, test_domain):
        post = Post(title="Test", slug="test", content="Hello")
        post.post_meta = PostMeta(likes=10)
        return test_domain.repository_for(Post).add(post)

    def test_update_same_has_one_child_persists_changes(
        self, test_domain, post_with_meta
    ):
        post_repo = current_domain.repository_for(Post)

        # The HasOne field records an "UPDATED" change when the test assigns the
        # changed child again.
        post = post_repo.get(post_with_meta.id)
        meta = post.post_meta
        meta.likes = 42
        post.post_meta = meta

        post_repo.add(post)

        refreshed = post_repo.get(post_with_meta.id)
        assert refreshed.post_meta is not None
        assert refreshed.post_meta.likes == 42

    def test_replace_has_one_child_with_new_instance(self, test_domain, post_with_meta):
        post_repo = current_domain.repository_for(Post)

        post = post_repo.get(post_with_meta.id)
        old_meta_id = post.post_meta.id

        post.post_meta = PostMeta(likes=99)
        post_repo.add(post)

        refreshed = post_repo.get(post_with_meta.id)
        assert refreshed.post_meta is not None
        assert refreshed.post_meta.likes == 99
        assert refreshed.post_meta.id != old_meta_id

    def test_direct_child_mutation_without_reassignment(
        self, test_domain, post_with_meta
    ):
        post_repo = current_domain.repository_for(Post)

        post = post_repo.get(post_with_meta.id)
        post.post_meta.likes = 77
        assert post.post_meta.state_.is_changed

        post_repo.add(post)

        refreshed = post_repo.get(post_with_meta.id)
        assert refreshed.post_meta.likes == 77
