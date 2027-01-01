"""Which assignments to the link of a child entity run the invariants of its parent."""

import pytest

from protean import Aggregate, Entity
from protean.core.entity import invariant
from protean.fields import field

ran = []


class Recorder(Aggregate, abstract=True):
    @invariant.pre
    def record_pre(self):
        ran.append("pre")

    @invariant.post
    def record_post(self):
        ran.append("post")


class Crate(Recorder):
    parts: list["Part"] = field(default_factory=list, via="crate_id")


class Part(Entity, part_of=Crate):
    name: str | None = None


class Shelf(Recorder):
    code: str = field(identifier=True, max_length=10)
    books: list["Book"] = field(default_factory=list, via="shelf_code")
    spares: list["Book"] = field(default_factory=list, via="spare_of")


class Book(Entity, part_of=Shelf):
    name: str | None = None


class Rack(Recorder):
    spares: list["Tool"] = field(default_factory=list, via="spare_of")
    tools: list["Tool"] = field(default_factory=list)


class Tool(Entity, part_of=Rack):
    name: str | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (Crate, Part, Shelf, Book, Rack, Tool):
        test_domain.register(element)
    test_domain.init(traverse=False)


@pytest.mark.parametrize(
    ("build", "link", "expected"),
    [
        (lambda: Crate(parts=[Part()]).parts[0], "crate_id", []),
        (lambda: Shelf(code="a", books=[Book()]).books[0], "shelf_code", []),
        (lambda: Shelf(code="a", books=[Book()]).books[0], "spare_of", ["pre", "post"]),
        (lambda: Rack(tools=[Tool()]).tools[0], "rack_id", ["pre", "post"]),
    ],
    ids=[
        "via_names_the_default_link",
        "via_names_the_parent_and_its_identifier",
        "via_names_another_link",
        "default_link_of_a_later_field",
    ],
)
def test_assigning_a_link(build, link, expected):
    child = build()
    ran.clear()

    setattr(child, link, "other")

    assert getattr(child, link) == "other"
    assert ran == expected
