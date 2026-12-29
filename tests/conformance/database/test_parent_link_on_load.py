"""A child invariant that reads its parent runs on load with a ``uuid`` identity."""

from uuid import UUID

import pytest

from protean import Aggregate, Entity, invariant
from protean.exceptions import ValidationError
from protean.fields import auto, field
from protean.port.database import DatabaseCapabilities


class Blog(Aggregate):
    blog_id: UUID = auto(identifier=True)
    limit: int = 10
    notes: list["Note"] = field(via="blog_blog_id", default_factory=list)
    banner: "Banner | None" = field(via="blog_blog_id", default=None)


class Note(Entity, part_of=Blog):
    text: str = field(max_length=50)

    @invariant.post
    def text_fits_the_blog_limit(self):
        if self.blog is not None and len(self.text) > self.blog.limit:
            raise ValidationError({"text": ["too long for this blog"]})


class Banner(Entity, part_of=Blog):
    text: str = field(max_length=50)

    @invariant.post
    def text_fits_the_blog_limit(self):
        if self.blog is not None and len(self.text) > self.blog.limit:
            raise ValidationError({"text": ["too long for this blog"]})


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.config["identity_type"] = "uuid"
    test_domain.register(Blog)
    test_domain.register(Note)
    test_domain.register(Banner)
    test_domain.init(traverse=False)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
def test_a_child_invariant_reads_the_loaded_parent_with_a_uuid_identity(
    db, test_domain
):
    blog = Blog(notes=[Note(text="ok")], banner=Banner(text="hi"))
    test_domain.repository_for(Blog).add(blog)

    loaded = test_domain.repository_for(Blog).get(blog.blog_id)

    assert loaded.notes[0].blog is loaded
    assert loaded.banner.blog is loaded
