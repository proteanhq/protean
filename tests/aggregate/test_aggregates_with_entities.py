import pytest

from protean.exceptions import IncorrectUsageError

from .aggregate_elements import Comment, Post, PostMeta


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Post)
    test_domain.register(PostMeta)
    test_domain.register(Comment)
    test_domain.init(traverse=False)


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestAggregatesWithEntities:
    @pytest.fixture
    def persisted_post(self, test_domain):
        post = test_domain.repository_for(Post)._dao.create(
            title="Test Post", slug="test-post", content="Do Re Mi Fa"
        )
        return post

    def test_that_an_entity_can_be_added(self, persisted_post):
        comment = Comment(content="So La Ti Do")
        persisted_post.comments.append(comment)

        assert comment in persisted_post.comments

    def test_that_the_parent_is_associated_with_child_once_added_to_parent(
        self, persisted_post
    ):
        comment = Comment(content="So La Ti Do")
        persisted_post.comments.append(comment)

        assert comment.post_id is not None

    def test_that_adding_an_existing_entity_does_not_create_duplicates(
        self, persisted_post
    ):
        comment = Comment(content="So La Ti Do")
        persisted_post.comments.append(comment)

        assert comment in persisted_post.comments
        assert len(persisted_post.comments) == 1

        with pytest.raises(IncorrectUsageError, match="is already in"):
            persisted_post.comments.append(comment)

        assert comment in persisted_post.comments
        assert len(persisted_post.comments) == 1

    def test_that_an_entity_can_be_removed(self, persisted_post):
        comment = Comment(content="So La Ti Do")
        persisted_post.comments.append(comment)

        assert comment in persisted_post.comments

        persisted_post.comments.remove(comment)
        assert comment not in persisted_post.comments

    def test_that_one_entity_amongst_many_can_be_removed(self, persisted_post):
        comment1 = Comment(content="So La Ti Do")
        comment2 = Comment(content="Sa Re Ga Ma")
        persisted_post.comments.append(comment1)
        persisted_post.comments.append(comment2)

        assert comment1 in persisted_post.comments
        assert comment2 in persisted_post.comments
        assert len(persisted_post.comments) == 2

        persisted_post.comments.remove(comment1)

        assert len(persisted_post.comments) == 1
        assert comment1 not in persisted_post.comments
        assert comment2 in persisted_post.comments
        assert comment2.id == persisted_post.comments[0].id

    def test_that_all_entities_can_be_removed(self, persisted_post):
        comment1 = Comment(content="So La Ti Do")
        comment2 = Comment(content="Sa Re Ga Ma")
        persisted_post.comments.append(comment1)
        persisted_post.comments.append(comment2)

        assert comment1 in persisted_post.comments
        assert comment2 in persisted_post.comments
        assert len(persisted_post.comments) == 2

        persisted_post.comments.remove(comment1)
        persisted_post.comments.remove(comment2)

        assert len(persisted_post.comments) == 0

    def test_conversion_of_enclosed_entity_values_to_dict(self, persisted_post):
        comment1 = Comment(content="So La Ti Do")
        comment2 = Comment(content="Sa Re Ga Ma")
        persisted_post.comments.append(comment1)
        persisted_post.comments.append(comment2)

        assert persisted_post.to_dict() == {
            "id": persisted_post.id,
            "title": "Test Post",
            "slug": "test-post",
            "content": "Do Re Mi Fa",
            "posted_at": persisted_post.posted_at.isoformat(),
            "meta": None,
            "comments": [
                {
                    "id": comment1.id,
                    "content": "So La Ti Do",
                    "commented_at": comment1.commented_at.isoformat(),
                },
                {
                    "id": comment2.id,
                    "content": "Sa Re Ga Ma",
                    "commented_at": comment2.commented_at.isoformat(),
                },
            ],
            "_version": -1,
        }
