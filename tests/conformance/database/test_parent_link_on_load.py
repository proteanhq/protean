"""A child invariant that reads its parent runs on load with a ``uuid`` identity."""

import pytest

from protean import invariant
from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.exceptions import ValidationError
from protean.fields import Auto, HasMany, HasOne, Integer, String
from protean.port.database import DatabaseCapabilities


class Blog(BaseAggregate):
    blog_id = Auto(identifier=True, identity_type="uuid")
    limit = Integer(default=10)
    notes = HasMany("Note")
    banner = HasOne("Banner")


class Note(BaseEntity):
    text = String(max_length=50, required=True)

    @invariant.post
    def text_fits_the_blog_limit(self):
        if self.blog is not None and len(self.text) > self.blog.limit:
            raise ValidationError({"text": ["too long for this blog"]})


class Banner(BaseEntity):
    text = String(max_length=50, required=True)

    @invariant.post
    def text_fits_the_blog_limit(self):
        if self.blog is not None and len(self.text) > self.blog.limit:
            raise ValidationError({"text": ["too long for this blog"]})


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Blog)
    test_domain.register(Note, part_of=Blog)
    test_domain.register(Banner, part_of=Blog)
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
