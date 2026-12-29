import pytest

from protean import Aggregate, Entity
from protean.exceptions import ValidationError
from protean.fields import field


class Tag(Entity, part_of="Post"):
    name: str


class Post(Aggregate):
    title: str | None = None
    tags: list[Tag] = field(default_factory=list)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Post)
    test_domain.register(Tag)
    test_domain.init(traverse=False)


def test_builds_entity():
    tag = Tag.from_dict({"name": "a"})

    assert isinstance(tag, Tag)
    assert tag.name == "a"


def test_reports_missing_required_field():
    with pytest.raises(ValidationError) as exc:
        Tag.from_dict({})

    assert exc.value.messages == {"name": ["is required"]}


@pytest.mark.parametrize("key", ["_owner", "_root"])
def test_refuses_hierarchy_key(key):
    post = Post(title="t")

    with pytest.raises(ValidationError) as exc:
        Tag.from_dict({"name": "a", key: post})

    assert list(exc.value.messages) == [key]


@pytest.mark.parametrize("data", [[], "name", None])
def test_refuses_input_that_is_not_a_dict(data):
    with pytest.raises(TypeError) as exc:
        Tag.from_dict(data)

    assert str(exc.value) == (
        f"Tag.from_dict() takes a dict, but received {type(data).__name__}."
    )
