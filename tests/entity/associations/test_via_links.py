"""A child that names its foreign key with ``via`` stores one identifier per association (#2863)."""

import datetime
from collections import Counter
from contextlib import nullcontext
from itertools import permutations

import pytest

from protean import (
    Aggregate,
    DatabaseModel,
    Entity,
    Event,
    Repository,
    UnitOfWork,
    invariant,
)
from protean.adapters.database.memory import MemorySession
from protean.core.aggregate import apply, atomic_change
from protean.exceptions import (
    IncorrectUsageError,
    ObjectNotFoundError,
    ValidationError,
)
from protean.fields import DateTime, HasMany, HasOne, Reference, auto, field, timestamp
from protean.infra.dao import DAO
from protean.port.database import DatabaseCapabilities
from protean.utils.reflection import attributes

REFUSED = "refused-writer"


class Writer(Aggregate):
    name: str | None = field(max_length=50, default=None)
    posts = HasMany("Post", via="writer_uuid")


class Post(Entity, part_of=Writer):
    title: str | None = field(max_length=100, default=None)
    writer_uuid: str | None = None

    @invariant.post
    def writer_is_not_refused(self):
        if self.writer_uuid == REFUSED:
            raise ValidationError({"writer_uuid": ["refused writer"]})


class Product(Aggregate):
    sku: str = field(identifier=True, max_length=20)
    manual: "Manual | None" = field(via="manual_sku", default=None)


class Manual(Entity, part_of=Product):
    content: str | None = None


class Blog(Aggregate):
    name: str | None = None
    notes: list["Note"] = field(default_factory=list)


class Note(Entity, part_of=Blog):
    text: str | None = None


class Author(Aggregate):
    name: str | None = field(max_length=50, default=None)
    posts_default = HasMany("BlogPost")
    posts_custom = HasMany("BlogPost", via="author_uuid")


class BlogPost(Entity, part_of=Author):
    title: str | None = field(max_length=100, default=None)
    author_id: str | None = None
    author_uuid: str | None = None


class Profile(Aggregate):
    avatar: "Avatar | None" = None
    badges: list["Badge"] = field(default_factory=list)
    pins_default: list["Pin"] = field(default_factory=list)
    pins_custom: list["Pin"] = field(via="pinned_by", default_factory=list)
    pin_of_the_day: "Pin | None" = field(via="daily_for", default=None)


class Avatar(Entity, part_of=Profile):
    url: str | None = None


class Badge(Entity, part_of=Profile):
    label: str | None = None


class Pin(Entity, part_of=Profile):
    title: str | None = None


class Department(Aggregate):
    name: str | None = None
    # The association with ``via`` comes first on purpose.
    deputy = HasOne("Manager", via="deputy_of")
    head = HasOne("Manager")


class Manager(Entity, part_of=Department):
    name: str | None = None
    deputy_of: str | None = None


class Organization(Aggregate):
    org_code: str = field(identifier=True, max_length=10)
    employees: list["Person"] = field(via="employer_code", default_factory=list)
    contractors: list["Person"] = field(via="contractor_for", default_factory=list)


class Person(Entity, part_of=Organization):
    name: str | None = None


ELEMENTS = [
    Writer,
    Post,
    Product,
    Manual,
    Blog,
    Note,
    Author,
    BlogPost,
    Profile,
    Avatar,
    Badge,
    Pin,
    Department,
    Manager,
    Organization,
    Person,
]


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in ELEMENTS:
        test_domain.register(element)
    test_domain.init(traverse=False)


def _stored(test_domain, aggregate):
    repo = test_domain.repository_for(type(aggregate))
    repo.add(aggregate)
    identifier = getattr(aggregate, "sku", None) or getattr(aggregate, "org_code", None)
    return repo.get(identifier or aggregate.id)


def _titles(children):
    return [child.title for child in children]


class TestStoredAttributes:
    @pytest.mark.parametrize(
        ("child", "expected"),
        [
            (Post, ["title", "writer_uuid", "id"]),
            (Manual, ["content", "id", "manual_sku"]),
            (Note, ["text", "id", "blog_id"]),
            (BlogPost, ["title", "author_id", "author_uuid", "id"]),
            (Manager, ["name", "deputy_of", "id", "department_id"]),
            (Person, ["name", "id", "employer_code", "contractor_for"]),
        ],
        ids=lambda value: value.__name__ if isinstance(value, type) else "",
    )
    def test_a_child_stores_one_identifier_per_association(self, child, expected):
        assert list(attributes(child)) == expected

    def test_a_second_init_changes_nothing(self, test_domain):
        before = {element: list(attributes(element)) for element in ELEMENTS}

        test_domain.init(traverse=False)

        assert {element: list(attributes(element)) for element in ELEMENTS} == before

    def test_the_association_without_via_keeps_the_own_link(self):
        reference = attributes(Manager)["department_id"].reference

        assert reference.get_attribute_name() == "department_id"
        assert list(reference.extra_links) == ["deputy_of"]


class TestReassignedLink:
    @pytest.fixture
    def writers(self, test_domain):
        first = Writer(name="a1", posts=[Post(title="p")])
        second = Writer(name="a2")
        return _stored(test_domain, first), _stored(test_domain, second)

    def test_a_new_identifier_resolves_the_new_parent(self, writers):
        loaded, other = writers
        post = loaded.posts[0]
        assert post.writer is loaded

        post.writer_uuid = other.id

        assert post.writer.id == other.id
        assert post.writer.name == "a2"

    def test_the_same_identifier_keeps_the_loaded_parent(self, writers):
        loaded, _ = writers
        post = loaded.posts[0]

        post.writer_uuid = loaded.id

        assert post.writer is loaded

    def test_none_drops_the_parent(self, writers):
        post = writers[0].posts[0]

        post.writer_uuid = None

        assert post.writer is None

    def test_a_failed_invariant_restores_the_identifier_and_the_parent(self, writers):
        loaded, _ = writers
        post = loaded.posts[0]

        with pytest.raises(ValidationError) as exc:
            post.writer_uuid = REFUSED

        assert exc.value.messages == {"writer_uuid": ["refused writer"]}
        assert post.writer_uuid == loaded.id
        assert post.writer is loaded

    def test_a_has_one_child_resolves_the_new_parent(self, test_domain):
        loaded = _stored(test_domain, Product(sku="s-1", manual=Manual(content="m")))
        _stored(test_domain, Product(sku="s-2"))
        assert loaded.manual.product is loaded

        loaded.manual.manual_sku = "s-2"

        assert loaded.manual.product.sku == "s-2"

    def test_a_load_leaves_the_child_unchanged(self, writers):
        post = writers[0].posts[0]

        assert post.writer is writers[0]
        assert post.state_.is_changed is False


class TestAssignedParent:
    def test_the_parent_object_writes_the_via_attribute(self, test_domain):
        loaded = _stored(test_domain, Writer(name="a1", posts=[Post(title="p")]))
        other = Writer(name="a2")
        post = loaded.posts[0]

        post.writer = other

        assert post.writer_uuid == other.id
        assert post.writer is other

    def test_none_clears_the_via_attribute(self):
        post = Writer(name="a1", posts=[Post(title="p")]).posts[0]

        post.writer = None

        assert post.writer_uuid is None
        assert post.writer is None

    def test_the_constructor_takes_the_parent_object(self):
        writer = Writer(name="a1")

        post = Post(title="p", writer=writer)

        assert post.writer_uuid == writer.id
        assert post.writer is writer

    def test_the_constructor_checks_the_via_attribute(self):
        with pytest.raises(ValidationError) as exc:
            Post(title="p", writer_uuid=["not text"])

        assert exc.value.messages == {"writer_uuid": ["Input should be a valid string"]}

    def test_a_failed_invariant_restores_the_link(self, test_domain):
        writer = Writer(name="a1", posts=[Post(title="p")])
        post = writer.posts[0]

        with pytest.raises(ValidationError):
            post.writer = Writer(id=REFUSED, name="refused")

        assert post.writer_uuid == writer.id
        assert post.writer is writer


def _constructed(name, post):
    return Author(name="a", **{name: [post]})


def _appended(name, post):
    author = Author(name="a")
    getattr(author, name).append(post)
    return author


def _assigned(name, post):
    author = Author(name="a")
    setattr(author, name, [post])
    return author


class TestSharedChild:
    @pytest.mark.parametrize(
        "build",
        [_constructed, _appended, _assigned],
        ids=["constructor", "append", "assignment"],
    )
    @pytest.mark.parametrize(
        ("name", "other", "link", "empty_link"),
        [
            ("posts_custom", "posts_default", "author_uuid", "author_id"),
            ("posts_default", "posts_custom", "author_id", "author_uuid"),
        ],
        ids=["via", "default"],
    )
    def test_a_child_holds_and_loads_through_its_own_link_only(
        self, test_domain, build, name, other, link, empty_link
    ):
        author = build(name, BlogPost(title="p"))
        assert getattr(author, name)[0].author is author

        loaded = _stored(test_domain, author)

        assert _titles(getattr(loaded, name)) == ["p"]
        assert getattr(loaded, other) == []
        post = getattr(loaded, name)[0]
        assert getattr(post, link) == author.id
        assert getattr(post, empty_link) is None
        assert post.author is loaded
        assert post.state_.is_changed is False

    @pytest.mark.parametrize(
        ("name", "other", "link", "empty_link"),
        [
            ("deputy", "head", "deputy_of", "department_id"),
            ("head", "deputy", "department_id", "deputy_of"),
        ],
        ids=["via", "default"],
    )
    def test_a_has_one_child_holds_and_loads_through_its_own_link_only(
        self, test_domain, name, other, link, empty_link
    ):
        department = Department(name="d", **{name: Manager(name="m")})

        loaded = _stored(test_domain, department)

        manager = getattr(loaded, name)
        assert manager.name == "m"
        assert getattr(loaded, other) is None
        assert getattr(manager, link) == department.id
        assert getattr(manager, empty_link) is None
        assert manager.department is loaded

    def test_two_via_associations_load_apart(self, test_domain):
        loaded = _stored(
            test_domain,
            Organization(
                org_code="o-1",
                employees=[Person(name="e")],
                contractors=[Person(name="c")],
            ),
        )

        assert [person.name for person in loaded.employees] == ["e"]
        assert [person.name for person in loaded.contractors] == ["c"]
        assert loaded.employees[0].organization is loaded
        assert loaded.contractors[0].organization is loaded

    @pytest.mark.parametrize("name", ["posts_custom", "posts_default"])
    def test_a_new_identifier_on_the_held_link_resolves_the_new_parent(
        self, test_domain, name
    ):
        loaded = _stored(test_domain, Author(name="a", **{name: [BlogPost(title="p")]}))
        other = _stored(test_domain, Author(name="b"))
        post = getattr(loaded, name)[0]
        assert post.author is loaded

        setattr(
            post, "author_uuid" if name == "posts_custom" else "author_id", other.id
        )

        assert post.author.id == other.id

    def test_the_own_link_of_a_child_held_by_the_other_link_resolves_its_parent(
        self, test_domain
    ):
        loaded = _stored(
            test_domain, Author(name="a", posts_custom=[BlogPost(title="p")])
        )
        other = _stored(test_domain, Author(name="b"))
        post = loaded.posts_custom[0]
        assert post.author is loaded

        post.author_id = other.id

        assert post.author.id == other.id

    @pytest.mark.parametrize(
        ("source", "target"),
        [("posts_default", "posts_custom"), ("posts_custom", "posts_default")],
    )
    def test_a_moved_child_loads_in_the_new_field_only(
        self, test_domain, source, target
    ):
        loaded = _stored(
            test_domain, Author(name="a", **{source: [BlogPost(title="p")]})
        )
        post = getattr(loaded, source)[0]

        getattr(loaded, source).remove(post)
        getattr(loaded, target).append(post)
        assert post.author is loaded
        moved = _stored(test_domain, loaded)

        assert getattr(moved, source) == []
        assert _titles(getattr(moved, target)) == ["p"]

    def test_a_moved_has_one_child_loads_in_the_new_field_only(self, test_domain):
        loaded = _stored(test_domain, Department(name="d", deputy=Manager(name="m")))
        manager = loaded.deputy

        loaded.deputy = None
        loaded.head = manager
        moved = _stored(test_domain, loaded)

        assert moved.deputy is None
        assert moved.head.name == "m"


class Shop(Aggregate):
    name: str | None = None
    limit: int = 5
    open_orders: list["Order"] = field(default_factory=list)
    late_orders: list["Order"] = field(via="late_shop", default_factory=list)

    @invariant.post
    def holds_no_more_than_the_limit(self):
        if len(self.open_orders) + len(self.late_orders) > self.limit:
            raise ValidationError({"_entity": ["too many orders"]})


class Order(Entity, part_of=Shop):
    title: str | None = None

    @invariant.post
    def has_a_shop(self):
        if self._root is not None and not (self.shop_id or self.late_shop):
            raise ValidationError({"_entity": ["no shop"]})


class TestChangesOfASharedChild:
    @pytest.fixture(autouse=True)
    def register_shop(self, test_domain):
        test_domain.register(Shop)
        test_domain.register(Order)
        test_domain.init(traverse=False)

    def test_a_failed_list_change_restores_the_links_and_the_parent(self):
        order = Order(title="o")
        shop = Shop(name="s", late_orders=[order], limit=1)

        with pytest.raises(ValidationError):
            shop.late_orders = [Order(title="x"), Order(title="y")]

        assert shop.late_orders == [order]
        assert order.late_shop == shop.id
        assert order.shop_id is None
        assert order.shop is shop

    def test_remove_clears_the_link_after_the_invariants_of_the_child(self):
        order = Order(title="o")
        shop = Shop(name="s", late_orders=[order])

        shop.late_orders.remove(order)

        assert shop.late_orders == []
        assert order.late_shop is None
        assert order.shop is None


class Studio(Aggregate):
    name: str | None = None
    films = HasMany("Film", via="studio_ref")
    drafts = HasMany("Film")


class Film(Entity, part_of=Studio):
    title: str | None = None
    studio_ref: str = field(unique=True, max_length=77)


class Gallery(Aggregate):
    name: str | None = None
    shown = HasMany("Painting")
    stored = HasMany("Painting", via="store_ref")


class Painting(Entity, part_of=Gallery):
    title: str | None = None
    gallery_id: str = "none yet"
    store_ref: str | None = None


class Museum(Aggregate):
    name: str | None = None
    exhibits = HasMany("Exhibit", via="museum_ref")


class Exhibit(Entity, part_of=Museum):
    title: str | None = None
    museum_ref: str = field(max_length=77)


class Archive(Aggregate):
    name: str | None = None
    papers = HasMany("Scroll")
    seal = HasOne("Scroll", via="sealed_in")


class Scroll(Entity, part_of=Archive):
    title: str | None = None
    sealed_in: str | None = field(frozen=True, default=None)


def _assign_none(film):
    film.studio = None


def _delete_parent(film):
    del film.studio


class TestDeclaredFieldChecks:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        for element in (
            Studio,
            Film,
            Gallery,
            Painting,
            Museum,
            Exhibit,
            Archive,
            Scroll,
        ):
            test_domain.register(element)
        test_domain.init(traverse=False)

    def test_the_declared_field_keeps_its_options(self):
        link = attributes(Exhibit)["museum_ref"]

        assert (link.required, link.max_length) == (True, 77)
        assert "museum_id" not in attributes(Exhibit)
        assert attributes(Film)["studio_ref"].unique is True

    def test_a_required_link_loads_and_leaves_with_its_child(self, test_domain):
        museum = Museum(name="m")
        museum.exhibits.append(Exhibit(title="e", museum_ref="none yet"))
        loaded = _stored(test_domain, museum)
        assert loaded.exhibits[0].museum_ref == museum.id

        loaded.exhibits.remove(loaded.exhibits[0])

        assert _stored(test_domain, loaded).exhibits == []

    def test_none_as_the_parent_of_a_required_link_is_refused(self):
        museum = Museum(name="m", exhibits=[Exhibit(title="e", museum_ref="none yet")])
        exhibit = museum.exhibits[0]

        with pytest.raises(ValidationError) as exc:
            exhibit.museum = None

        assert exc.value.messages == {"museum_ref": ["Input should be a valid string"]}
        assert exhibit.museum_ref == museum.id
        assert exhibit.museum is museum

    def test_none_as_the_parent_is_refused_by_the_required_link_of_another_field(self):
        studio = Studio(name="s", films=[Film(title="f", studio_ref="none yet")])
        film = studio.films[0]

        with pytest.raises(ValidationError) as exc:
            film.studio = None

        assert exc.value.messages == {"studio_ref": ["Input should be a valid string"]}
        assert film.studio_ref == studio.id
        assert film.studio is studio

    @pytest.mark.parametrize("unlink", [_assign_none, _delete_parent])
    @pytest.mark.parametrize("in_block", [False, True], ids=["alone", "atomic_change"])
    def test_a_refused_unlink_leaves_every_link_of_the_child(self, unlink, in_block):
        studio = Studio(name="s", films=[Film(title="f", studio_ref="none yet")])
        film = studio.films[0]
        studio.drafts.append(film)

        with atomic_change(studio) if in_block else nullcontext():
            with pytest.raises(ValidationError) as exc:
                unlink(film)

            assert exc.value.messages == {
                "studio_ref": ["Input should be a valid string"]
            }
            assert (film.studio_id, film.studio_ref) == (studio.id, studio.id)
            assert film.studio is studio

    def test_adding_to_another_field_keeps_a_frozen_link(self):
        archive = Archive(name="a")
        scroll = Scroll(title="s", sealed_in="elsewhere")

        archive.papers.append(scroll)

        assert (scroll.archive_id, scroll.sealed_in) == (archive.id, "elsewhere")

    def test_removal_keeps_a_frozen_link(self):
        archive = Archive(name="a")
        scroll = Scroll(title="s", sealed_in=archive.id)
        archive.seal = scroll

        archive.seal = None

        assert archive.seal is None
        assert scroll.sealed_in == archive.id

    def test_the_constructor_keeps_a_required_link_given_no_parent(self):
        exhibit = Exhibit(title="e", museum=None, museum_ref="m-1")

        assert exhibit.museum_ref == "m-1"

    def test_removal_from_a_shared_child_leaves_a_required_link(self):
        studio = Studio(name="s", films=[Film(title="f", studio_ref="none yet")])
        film = studio.films[0]

        studio.films.remove(film)

        assert studio.films == []
        assert film.studio_ref == studio.id

    def test_removal_leaves_a_declared_default_link_that_takes_no_none(self):
        gallery = Gallery(name="g", shown=[Painting(title="p")])
        painting = gallery.shown[0]

        gallery.shown.remove(painting)

        assert gallery.shown == []
        assert painting.gallery_id == gallery.id


class LedgerOpened(Event, part_of="Ledger"):
    ledger_id: str | None = None


class EntryAdded(Event, part_of="Ledger"):
    ledger_id: str | None = None
    entry_id: str | None = None


class EntryFlagged(Event, part_of="Ledger"):
    ledger_id: str | None = None
    entry_id: str | None = None


class EntryDropped(Event, part_of="Ledger"):
    ledger_id: str | None = None
    entry_id: str | None = None


class Ledger(Aggregate, event_sourced=True):
    ledger_id: str = auto(identifier=True)
    entries: list["Entry"] = field(via="ledger_ledger_id", default_factory=list)
    flagged: list["Entry"] = field(via="flagged_in", default_factory=list)

    @apply
    def opened(self, event: LedgerOpened):
        self.ledger_id = event.ledger_id

    @apply
    def added(self, event: EntryAdded):
        self.entries.append(Entry(id=event.entry_id))

    @apply
    def moved(self, event: EntryFlagged):
        entry = next((c for c in self.entries if c.id == event.entry_id), None)
        if entry is None:
            raise ObjectNotFoundError("No linked entities matching criteria found")
        self.entries.remove(entry)
        self.flagged.append(entry)

    @apply
    def dropped(self, event: EntryDropped):
        self.flagged.remove(next(f for f in self.flagged if f.id == event.entry_id))


class Entry(Entity, part_of=Ledger):
    pass


class TestEventSourcedParent:
    @pytest.fixture(autouse=True)
    def register_ledger(self, test_domain):
        test_domain.register(Ledger)
        test_domain.register(Entry)
        for event in (LedgerOpened, EntryAdded, EntryFlagged, EntryDropped):
            test_domain.register(event)
        test_domain.init(traverse=False)

    def test_a_child_is_added_moved_and_dropped_on_replay(self, test_domain):
        ledger = Ledger._create_new(ledger_id="l-1")
        ledger.raise_(LedgerOpened(ledger_id="l-1"))
        ledger.raise_(EntryAdded(ledger_id="l-1", entry_id="e-1"))
        assert ledger.entries[0].flagged_in is None
        ledger.raise_(EntryFlagged(ledger_id="l-1", entry_id="e-1"))
        test_domain.repository_for(Ledger).add(ledger)

        loaded = test_domain.repository_for(Ledger).get("l-1")

        assert loaded.entries == []
        entry = loaded.flagged[0]
        assert entry.id == "e-1"
        assert entry.flagged_in == "l-1"
        assert entry.ledger_ledger_id is None
        assert entry.ledger is loaded

        loaded.raise_(EntryDropped(ledger_id="l-1", entry_id="e-1"))
        test_domain.repository_for(Ledger).add(loaded)
        assert test_domain.repository_for(Ledger).get("l-1").flagged == []

    def test_the_constructor_clears_the_link_of_another_field(self):
        entry = Entry(ledger_ledger_id="l-0")

        ledger = Ledger(ledger_id="l-1", flagged=[entry])

        assert ledger.flagged[0] is entry
        assert (entry.ledger_ledger_id, entry.flagged_in) == (None, "l-1")

    def test_a_link_assignment_outside_apply_is_refused(self):
        ledger = Ledger._create_new(ledger_id="l-1")
        ledger.raise_(LedgerOpened(ledger_id="l-1"))
        ledger.raise_(EntryAdded(ledger_id="l-1", entry_id="e-1"))

        with pytest.raises(IncorrectUsageError):
            ledger.entries[0].flagged_in = "l-2"

        assert ledger.entries[0].flagged_in is None


class Track(Entity, part_of="Album"):
    title: str | None = None
    bonus_of: str | None = None


class Album(Aggregate):
    code: str = field(identifier=True, max_length=10)
    bonus = HasMany("Track", via="bonus_of")
    tracks: list[Track] = field(default_factory=list)


class TestDescriptorBesideAnnotation:
    def test_each_field_reads_its_own_link(self, test_domain):
        test_domain.register(Album)
        test_domain.register(Track)
        test_domain.init(traverse=False)
        assert list(attributes(Track)) == ["title", "bonus_of", "id", "album_id"]

        album = Album(code="a-1", bonus=[Track(title="b")], tracks=[Track(title="t")])
        test_domain.repository_for(Album).add(album)
        loaded = test_domain.repository_for(Album).get("a-1")

        assert _titles(loaded.bonus) == ["b"]
        assert _titles(loaded.tracks) == ["t"]
        assert loaded.bonus[0].album_id is None
        # The annotated field sets no ``via``, so its link is the own one.
        assert Track(title="x", album=album).album_id == "a-1"
        assert loaded.tracks[0].album is loaded


class Garage(Aggregate):
    name: str | None = None
    cars = HasMany("Car", via="garage_uuid")


class Car(Entity, part_of=Garage):
    plate: str | None = None


class Shelf(Aggregate):
    code: str = field(identifier=True, max_length=10)
    items: list["Item"] = field(via="shelf_code", default_factory=list)


class Item(Entity, part_of=Shelf):
    label: str | None = None


class TestOtherChildren:
    def test_a_child_that_does_not_declare_its_via_still_raises(self, test_domain):
        test_domain.register(Garage)
        test_domain.register(Car)
        test_domain.init(traverse=False)

        assert "garage_id" in attributes(Car)
        with pytest.raises(ValidationError) as exc:
            Garage(name="g", cars=[Car(plate="p")])
        assert exc.value.messages == {
            "garage_uuid": ["Object has no attribute 'garage_uuid'"]
        }

    def test_a_declared_reference_keeps_its_link(self, test_domain):
        test_domain.register(Shelf)
        test_domain.register(Item)
        test_domain.init(traverse=False)

        assert list(attributes(Item)) == ["label", "id", "shelf_code"]


class TestQueries:
    def _message(self, test_domain, child, **criteria):
        with pytest.raises(KeyError) as exc:
            test_domain.repository_for(child)._dao.query.filter(**criteria).all()
        return exc.value.args[0]

    def test_a_query_filters_on_the_via_attribute(self, test_domain):
        writer = _stored(test_domain, Writer(name="a1", posts=[Post(title="p")]))
        dao = test_domain.repository_for(Post)._dao

        assert _titles(dao.query.filter(writer_uuid=writer.id).all().items) == ["p"]

    def test_a_query_on_the_reference_names_the_via_attribute(self, test_domain):
        assert self._message(test_domain, Post, writer="w-1") == (
            "`writer` on `Post` is a reference, and a query names its link: "
            "`writer_uuid`"
        )

    def test_a_query_on_the_reference_names_each_link(self, test_domain):
        assert self._message(test_domain, BlogPost, author="a-1").endswith(
            "a query names its link: `author_id`, `author_uuid`"
        )

    def test_a_query_on_the_dropped_link_is_refused(self, test_domain):
        assert "`writer_id` is not a field on `Post`" in self._message(
            test_domain, Post, writer_id="w-1"
        )


def _reload_alone(test_domain, child):
    """Return ``child`` as its own table holds it, with no parent loaded."""
    return test_domain.repository_for(type(child))._dao.get(child.id)


class TestChildThatAlreadyHasItsParent:
    def _built(self, author):
        return BlogPost(title="p", author=author)

    def _given(self, author):
        post = BlogPost(title="p")
        post.author = author
        return post

    @pytest.mark.parametrize("make", ["_built", "_given"])
    def test_adding_it_keeps_only_the_link_of_that_field(self, test_domain, make):
        author = Author(name="a")
        post = getattr(self, make)(author)
        assert post.author_id == author.id

        author.posts_custom.append(post)

        assert (post.author_id, post.author_uuid) == (None, author.id)
        assert post.author is author
        loaded = _stored(test_domain, author)
        assert loaded.posts_default == []
        assert _titles(loaded.posts_custom) == ["p"]

    def test_a_has_one_field_keeps_only_its_own_link(self, test_domain):
        department = Department(name="d")
        manager = Manager(name="m", department=department)

        department.deputy = manager

        assert manager.department_id is None
        loaded = _stored(test_domain, department)
        assert loaded.head is None
        assert loaded.deputy.name == "m"

    def test_an_annotated_field_keeps_only_its_own_link(self, test_domain):
        test_domain.register(Band)
        test_domain.register(Song)
        test_domain.init(traverse=False)
        band = Band(name="b")
        song = Song(title="s", band=band)
        assert song.band_id == band.id

        band.covers.append(song)

        assert (song.band_id, song.covered_by) == (None, band.id)

    def test_the_link_to_another_parent_goes(self):
        first, second = Author(name="a"), Author(name="b")
        post = BlogPost(title="p", author=first)

        second.posts_custom.append(post)

        assert (post.author_id, post.author_uuid) == (None, second.id)
        assert post.author is second

    def test_a_child_in_two_fields_keeps_both_links(self, test_domain):
        author = Author(name="a", posts_default=[BlogPost(title="p")])
        post = author.posts_default[0]

        author.posts_custom.append(post)

        assert (post.author_id, post.author_uuid) == (author.id, author.id)

        author.posts_default.remove(post)

        assert (post.author_id, post.author_uuid) == (None, author.id)
        # The author is not stored, so a read could not fetch it again.
        assert post.author is author

    def test_a_has_one_child_in_two_fields_keeps_both_links(self):
        department = Department(name="d", deputy=Manager(name="m"))
        manager = department.deputy

        department.head = manager

        assert manager.department_id == manager.deputy_of == department.id

    @pytest.mark.parametrize(
        "sibling",
        [
            {"avatar": lambda: Avatar(id="same", url="u")},
            {"badges": lambda: [Badge(id="same", label="b")]},
        ],
        ids=["has_one", "has_many"],
    )
    @pytest.mark.parametrize("name", ["pins_custom", "pin_of_the_day"])
    def test_a_child_of_another_type_with_the_same_identifier_keeps_no_link(
        self, test_domain, sibling, name
    ):
        profile = Profile(**{key: make() for key, make in sibling.items()})
        pin = Pin(id="same", title="p", profile=profile)
        assert pin.profile_id == profile.id

        if name == "pins_custom":
            profile.pins_custom.append(pin)
        else:
            profile.pin_of_the_day = pin

        assert pin.profile_id is None
        loaded = _stored(test_domain, profile)
        assert loaded.pins_default == []
        held = getattr(loaded, name)
        assert (held[0] if name == "pins_custom" else held).title == "p"

    def test_another_object_of_the_same_child_keeps_the_link_of_its_field(
        self, test_domain
    ):
        author = _stored(
            test_domain, Author(name="a", posts_default=[BlogPost(title="p")])
        )
        held = author.posts_default[0]
        copy = BlogPost(id=held.id, title="p", author=author)

        author.posts_custom.append(copy)

        assert (copy.author_id, copy.author_uuid) == (author.id, author.id)

    def test_a_stored_child_assigned_back_stays_unchanged(self, test_domain):
        department = Department(name="d", deputy=Manager(name="m"))
        manager = department.deputy
        department.head = manager
        loaded = _stored(test_domain, department)
        head = loaded.head

        loaded.head = head

        assert head.deputy_of == department.id
        assert head.state_.is_changed is False


class TestUnlinkedParent:
    @pytest.mark.parametrize("name", ["posts_custom", "posts_default"])
    def test_none_clears_the_link_that_holds_the_child(self, test_domain, name):
        loaded = _stored(test_domain, Author(name="a", **{name: [BlogPost(title="p")]}))
        post = getattr(loaded, name)[0]
        assert post.author is loaded

        post.author = None

        assert post.author is None
        assert getattr(post, "author_id", None) is None
        assert post.author_uuid is None

    def test_none_clears_a_link_that_an_annotation_adds(self, test_domain):
        test_domain.register(Band)
        test_domain.register(Song)
        test_domain.init(traverse=False)
        song = Band(name="b", covers=[Song(title="s")]).covers[0]
        assert song.covered_by == song.band.id

        song.band = None

        assert song.band is None
        assert song.covered_by is None

    def test_none_in_the_constructor_clears_the_link_of_every_field(self, test_domain):
        test_domain.register(Band)
        test_domain.register(Song)
        test_domain.init(traverse=False)

        assert Song(title="s", band=None, covered_by="b-1").covered_by is None

    def test_none_in_the_constructor_clears_a_link_that_takes_none(self):
        assert Post(title="p", writer=None, writer_uuid="w-1").writer_uuid is None

    def test_another_parent_is_written_to_the_own_link_only(self):
        first, second = Author(name="a", posts_custom=[BlogPost(title="p")]), Author()
        post = first.posts_custom[0]

        post.author = second

        assert (post.author_id, post.author_uuid) == (second.id, first.id)
        assert post.author is second


class Song(Entity, part_of="Band"):
    title: str | None = None


class Band(Aggregate):
    name: str | None = None
    songs: list[Song] = field(default_factory=list)
    covers: list[Song] = field(default_factory=list, via="covered_by")


class Depot(Aggregate):
    name: str | None = None
    stored = HasMany("Crate", via="store_ref")
    lent = HasMany("Crate", via="lent_ref")


class Crate(Entity, part_of=Depot):
    title: str | None = None
    store_ref: str = "none yet"
    lent_ref: str | None = None


class TestEmptyVia:
    @pytest.mark.parametrize("via", ["", None])
    def test_an_empty_via_keeps_the_default_link(self, test_domain, via):
        class School(Aggregate):
            name: str | None = None
            pupils = HasMany("Pupil", via=via)

        class Pupil(Entity, part_of=School):
            name: str | None = None
            school_id: str | None = None

        test_domain.register(School)
        test_domain.register(Pupil)
        test_domain.init(traverse=False)

        school = School(name="Hill")
        school.pupils.append(Pupil(name="Ada"))

        assert School.__dict__["pupils"]._linked_attribute(School) == "school_id"
        assert school.pupils[0].school_id == school.id


class TestLinkWithADefault:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Depot)
        test_domain.register(Crate)
        test_domain.init(traverse=False)

    @pytest.fixture
    def alone(self, test_domain):
        depot = _stored(test_domain, Depot(name="d", lent=[Crate(title="c")]))
        return _reload_alone(test_domain, depot.lent[0])

    def test_a_read_finds_the_parent_through_the_other_link(self, alone):
        assert alone.store_ref == "none yet"
        assert alone.depot.name == "d"

    def test_a_new_identifier_in_the_other_link_resolves_the_new_parent(
        self, test_domain, alone
    ):
        other = _stored(test_domain, Depot(name="other"))
        assert alone.depot.name == "d"

        alone.lent_ref = other.id

        assert alone.depot.name == "other"

    def test_a_read_raises_when_no_link_names_a_stored_parent(self, alone):
        alone.lent_ref = "no such depot"

        with pytest.raises(ObjectNotFoundError, match="no such depot"):
            alone.depot

    def test_the_first_declared_via_is_the_own_link(self):
        depot = Depot(name="d")

        crate = Crate(title="c", depot=depot)

        assert (crate.store_ref, crate.lent_ref) == (depot.id, None)

    def test_none_is_refused_by_a_held_link_that_takes_no_none(self):
        depot = Depot(name="d", stored=[Crate(title="c")])

        with pytest.raises(ValidationError) as exc:
            depot.stored[0].depot = None

        assert list(exc.value.messages) == ["store_ref"]
        assert depot.stored[0].depot is depot


class Library(Aggregate):
    name: str | None = None
    photos = HasMany("Photo", via="photo_of")
    videos = HasMany("Video", via="video_of")


class TestSubclassOfAChild:
    @pytest.fixture(params=[Library, "Library"], ids=["class", "name"])
    def children(self, test_domain, request):
        test_domain.register(Library)

        # Each subclass is declared after its base is registered, so it inherits
        # the ``Reference`` that registration gave the base.
        class Media(Entity, part_of=request.param):
            title: str | None = None

        test_domain.register(Media)

        class Photo(Media, Entity, part_of=request.param):
            photo_of: str | None = None

        test_domain.register(Photo)

        class Video(Media, Entity, part_of=request.param):
            video_of: str | None = None

        test_domain.register(Video)

        test_domain.init(traverse=False)
        return {Media: "library_id", Photo: "photo_of", Video: "video_of"}

    def test_each_class_keeps_its_own_link_only(self, test_domain, children):
        def links():
            return {
                child: set(attributes(child)) - {"title", "id"} for child in children
            }

        expected = {child: {link} for child, link in children.items()}
        assert links() == expected

        test_domain.init(traverse=False)

        assert links() == expected

    def test_each_class_reads_and_writes_its_own_link(self, test_domain, children):
        library = _stored(test_domain, Library(name="l"))
        assert len(children) == 3
        for child, link in children.items():
            built = child(title="t", library=library)
            assert getattr(built, link) == library.id

            test_domain.repository_for(child)._dao.save(built)

            assert _reload_alone(test_domain, built).library.id == library.id
            assert child(title="t", library=None).library is None


class Kiosk(Aggregate):
    name: str | None = None
    papers = HasMany("Paper", via="kiosk_ref")


class Paper(Entity, part_of=Kiosk):
    title: str | None = None
    kiosk_ref: str = field(max_length=5)


class Tower(Aggregate):
    name: str | None = None
    floors = HasMany("Floor", via="tower_id")


class Floor(Entity, part_of=Tower):
    title: str | None = None
    tower_id: str = field(max_length=77)


class Slot(Aggregate):
    number: int = field(identifier=True)
    coins = HasMany("Coin", via="slot_number")


class Coin(Entity, part_of=Slot):
    title: str | None = None
    slot_number: int | None = None


class CoinModel(DatabaseModel, part_of=Coin, database_type="memory"):
    slot_number = "slot_column"


class Crew(Aggregate):
    name: str | None = None
    sailors: list["Sailor"] = field(via="crew_ref", default_factory=list)


class Sailor(Entity, part_of=Crew):
    title: str | None = None

    @invariant.post
    def crew_matches_its_link(self):
        if self.crew is not None and self.crew.id != self.crew_ref:
            raise ValidationError({"crew_ref": ["names another crew"]})


class TestParentGivenToADeclaredLink:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        for element in (
            Kiosk,
            Paper,
            Tower,
            Floor,
            Slot,
            Coin,
            CoinModel,
            Crew,
            Sailor,
        ):
            test_domain.register(element)
        test_domain.init(traverse=False)

    def test_the_constructor_checks_the_identifier_of_the_parent(self):
        with pytest.raises(ValidationError) as exc:
            Paper(title="p", kiosk=Kiosk(id="too-long", name="k"))

        assert exc.value.messages == {
            "kiosk_ref": ["String should have at most 5 characters"]
        }

    def test_the_parent_object_fills_a_required_link(self):
        assert Paper(title="p", kiosk=Kiosk(id="k-1", name="k")).kiosk_ref == "k-1"

    def test_a_wrong_parent_object_is_refused_under_its_own_name(self):
        with pytest.raises(ValidationError) as exc:
            Paper(title="p", kiosk=Tower(id="too-long", name="t"), kiosk_ref="k-1")

        # The identifier of the wrong object is too long for the link, and no error
        # names the link.
        assert list(exc.value.messages) == ["_entity"]
        assert "Kiosk" in exc.value.messages["_entity"][0]

    def test_a_via_with_the_default_name_keeps_the_declared_field(self, test_domain):
        link = attributes(Floor)["tower_id"]
        assert (link.required, link.max_length) == (True, 77)
        assert Floor(title="f", tower_id="t-1").tower_id == "t-1"

        tower = Tower(name="t")
        tower.floors.append(Floor(title="f", tower=tower))
        loaded = _stored(test_domain, tower)

        assert loaded.floors[0].tower_id == tower.id
        assert loaded.floors[0].tower is loaded

    def test_zero_is_an_identifier(self, test_domain):
        repo = test_domain.repository_for(Slot)
        repo.add(Slot(number=0))
        repo.add(Slot(number=1, coins=[Coin(title="c")]))
        coin = repo.get(1).coins[0]

        coin.slot_number = 0
        assert coin.slot.number == 0

        coin.slot_number = None
        assert coin.slot is None

    def test_a_query_names_a_link_that_is_stored_under_another_name(self, test_domain):
        with pytest.raises(KeyError) as exc:
            test_domain.repository_for(Coin)._dao.query.filter(slot=1).all()

        assert exc.value.args[0].endswith("a query names its link: `slot_number`")

    def test_the_invariants_run_after_the_link_and_the_parent_are_written(self):
        sailor = Crew(name="a", sailors=[Sailor(title="s")]).sailors[0]
        # The new crew is not stored, so an invariant that ran between the two
        # writes could not fetch it.
        other = Crew(name="b")

        sailor.crew = other

        assert sailor.crew_ref == other.id
        assert sailor.crew is other


class Stamp(Entity, part_of="Binder"):
    title: str | None = None
    rare_in: str | None = None


class Binder(Aggregate):
    code: str = field(identifier=True, max_length=10)
    # The annotated field comes first on purpose.
    loose: list[Stamp] = field(default_factory=list)
    rare = HasMany("Stamp", via="rare_in")
    sorted_in = HasMany("Stamp")


class TestAnnotationBeforeDescriptors:
    def test_the_descriptor_without_via_keeps_the_own_link(self, test_domain):
        test_domain.register(Binder)
        test_domain.register(Stamp)
        test_domain.init(traverse=False)
        binder = Binder(
            code="b-1",
            loose=[Stamp(title="l")],
            rare=[Stamp(title="r")],
            sorted_in=[Stamp(title="s")],
        )

        assert Stamp(title="x", binder=binder).binder_code == "b-1"
        test_domain.repository_for(Binder).add(binder)
        loaded = test_domain.repository_for(Binder).get("b-1")
        assert _titles(loaded.loose) == ["l"]
        assert _titles(loaded.rare) == ["r"]
        assert _titles(loaded.sorted_in) == ["s"]


class Leaflet(Entity, part_of="Rack"):
    title: str | None = None


class Rack(Aggregate):
    drafts: list[Leaflet] = field(via="draft_rack", default_factory=list)
    printed: list[Leaflet] = field(default_factory=list)


class TestTwoAnnotatedFields:
    def test_the_parent_is_written_to_the_link_of_the_first_field(self, test_domain):
        test_domain.register(Rack)
        test_domain.register(Leaflet)
        test_domain.init(traverse=False)
        rack = Rack()
        leaflet = Leaflet(title="l")

        leaflet.rack = rack

        assert leaflet.draft_rack == rack.id
        assert getattr(leaflet, "rack_id", None) is None


class Shelter(Aggregate):
    name: str | None = None
    guests = HasMany("Guest")
    regulars = HasMany("Guest", via="regular_at")
    host = HasOne("Guest", via="host_at")
    pets = HasMany("Pet")

    @invariant.post
    def has_a_guest_and_a_host(self):
        if self.name == "strict" and not (self.guests and self.host):
            raise ValidationError({"_entity": ["empty"]})
        if self.name == "closed" and (self.guests or self.host):
            raise ValidationError({"_entity": ["closed"]})


class Guest(Entity, part_of=Shelter):
    title: str | None = None
    regular_at: str | None = None
    host_at: str | None = None


class Pet(Entity, part_of=Shelter):
    title: str | None = None


class Board(Aggregate):
    name: str | None = None
    cards = HasMany("Card")
    card_of_the_day = HasOne("Card", via="daily_for")
    closed_at: datetime.datetime | None = None

    @invariant.post
    def card_is_saved_before_the_board_closes(self):
        card = self.card_of_the_day
        if self.closed_at and card and card.saved_at > self.closed_at:
            raise ValidationError({"_entity": ["closed"]})


class Card(Entity, part_of=Board):
    title: str | None = None
    daily_for: str | None = None
    saved_at: datetime.datetime = timestamp(on="save")
    updated_at = DateTime(auto_now=True)


class Machine(Aggregate):
    name: str | None = None
    parts = HasMany("Part")


class Part(Entity, part_of=Machine):
    name: str | None = None
    main = HasOne("Bolt", via="main_of")
    a = HasMany("Bolt")
    b = HasMany("Bolt", via="b_of")


class Bolt(Entity, part_of=Part):
    title: str | None = None
    b_of: str | None = None
    main_of: str | None = None


class Fleet(Aggregate):
    trucks = HasMany("Truck")
    spares = HasMany("Tyre", via="spare_of")
    winter_tyres = HasMany("Tyre", via="winter_of")


class Truck(Entity, part_of=Fleet):
    name: str | None = None
    tyres = HasMany("Tyre")


class Tyre(Entity, part_of=Truck):
    title: str | None = None
    spare_of: str | None = None
    winter_of: str | None = None


def _remove(children):
    children.remove(children[0])


def _pop(children):
    children.pop()


def _in_both_fields(test_domain):
    """Return a stored author whose two fields each hold their own object of one post."""
    author = Author(name="a", posts_default=[BlogPost(title="p")])
    author.posts_default[0].author_uuid = author.id
    loaded = _stored(test_domain, author)
    assert loaded.posts_default[0] is not loaded.posts_custom[0]
    assert loaded.posts_default[0].id == loaded.posts_custom[0].id
    return loaded


def _with_a_card_of_the_day(test_domain):
    """Return a stored board whose list and ``HasOne`` each hold their own object of one card."""
    board = Board(name="b", cards=[Card(title="p")])
    board.cards[0].daily_for = board.id
    loaded = _stored(test_domain, board)
    assert loaded.card_of_the_day is not loaded.cards[0]
    assert loaded.card_of_the_day.id == loaded.cards[0].id
    return loaded


def _strict_shelter(test_domain):
    """Return a stored shelter that refuses an empty field, and the object of one guest in each field."""
    shelter = Shelter(name="s", guests=[Guest(title="g")])
    guest = shelter.guests[0]
    guest.regular_at = guest.host_at = shelter.id
    shelter = _stored(test_domain, shelter)
    shelter.name = "strict"
    loaded = _stored(test_domain, shelter)
    copies = [loaded.guests[0], loaded.regulars[0], loaded.host]
    assert len({id(copy) for copy in copies}) == 3
    return loaded, copies


def _relaxed_shelter(test_domain, *links):
    """Return a stored shelter whose guest is also held through each of ``links``."""
    shelter = Shelter(name="relaxed", guests=[Guest(title="g")])
    for link in links:
        setattr(shelter.guests[0], link, shelter.id)
    return _stored(test_domain, shelter)


def _guest_links(guest):
    return (guest.shelter_id, guest.regular_at, guest.host_at)


class TestRemovalFromOneOfTwoFields:
    """A child removed from one field stays in the other after a save and a load (#3153)."""

    @pytest.fixture(autouse=True)
    def register_shared(self, test_domain):
        elements = (
            Shelter,
            Guest,
            Pet,
            Board,
            Card,
            Machine,
            Part,
            Bolt,
            Fleet,
            Truck,
            Tyre,
            Archive,
            Scroll,
            Studio,
            Film,
            Gallery,
            Painting,
        )
        for element in elements:
            test_domain.register(element)
        test_domain.init(traverse=False)

    @pytest.mark.parametrize("drop", [_remove, _pop, None], ids=["remove", "pop", "[]"])
    @pytest.mark.parametrize(
        ("name", "other", "link", "other_link"),
        [
            ("posts_default", "posts_custom", "author_id", "author_uuid"),
            ("posts_custom", "posts_default", "author_uuid", "author_id"),
        ],
        ids=["default", "via"],
    )
    def test_the_removed_child_loads_in_the_other_field_only(
        self, test_domain, drop, name, other, link, other_link
    ):
        author = _in_both_fields(test_domain)

        if drop is None:
            setattr(author, name, [])
        else:
            drop(getattr(author, name))
        loaded = _stored(test_domain, author)

        assert getattr(loaded, name) == []
        assert _titles(getattr(loaded, other)) == ["p"]
        post = getattr(loaded, other)[0]
        assert getattr(post, link) is None
        assert getattr(post, other_link) == author.id

    def test_the_kept_object_loses_the_link_before_a_save(self, test_domain):
        author = _in_both_fields(test_domain)
        kept = author.posts_custom[0]

        author.posts_default.pop()

        assert (kept.author_id, kept.author_uuid) == (None, author.id)
        assert kept.state_.is_changed is True
        assert kept.author is author

    def test_removal_from_both_fields_deletes_the_child(self, test_domain):
        """Guards the row deletion in ``_remove_with_descendants``, which clears no link."""
        author = _in_both_fields(test_domain)
        post_id = author.posts_default[0].id

        author.posts_default.pop()
        author.posts_custom.pop()
        loaded = _stored(test_domain, author)

        assert (loaded.posts_default, loaded.posts_custom) == ([], [])
        with pytest.raises(ObjectNotFoundError):
            test_domain.repository_for(BlogPost).get(post_id)

    def test_other_children_of_the_other_field_stay_unchanged(self, test_domain):
        author = _in_both_fields(test_domain)
        author.posts_custom.append(BlogPost(title="q"))
        author = _stored(test_domain, author)
        shared, single = sorted(author.posts_custom, key=lambda post: post.title)

        author.posts_default.pop()

        assert shared.state_.is_changed is True
        assert single.state_.is_changed is False
        assert single.author_uuid == author.id

    def test_a_kept_object_with_an_edited_link_keeps_the_edit(self, test_domain):
        author = _in_both_fields(test_domain)
        kept = author.posts_custom[0]
        kept.author_id = "another"

        author.posts_default.pop()

        assert kept.author_id == "another"

    def test_none_in_a_has_one_field_keeps_the_child_in_the_list(self, test_domain):
        loaded = _with_a_card_of_the_day(test_domain)

        loaded.card_of_the_day = None
        loaded = _stored(test_domain, loaded)

        assert loaded.card_of_the_day is None
        assert _titles(loaded.cards) == ["p"]
        assert loaded.cards[0].daily_for is None

    def test_removal_from_the_list_keeps_the_child_in_a_has_one_field(
        self, test_domain
    ):
        loaded = _with_a_card_of_the_day(test_domain)

        loaded.cards.pop()
        loaded = _stored(test_domain, loaded)

        assert loaded.cards == []
        assert loaded.card_of_the_day.title == "p"

    def test_another_has_one_child_unlinks_the_replaced_child(self, test_domain):
        loaded = _with_a_card_of_the_day(test_domain)

        loaded.card_of_the_day = Card(title="q")
        loaded = _stored(test_domain, loaded)

        assert loaded.card_of_the_day.title == "q"
        assert _titles(loaded.cards) == ["p"]
        assert loaded.cards[0].daily_for is None

    def test_another_object_of_the_has_one_child_keeps_every_link(self, test_domain):
        shelter, (guest, regular, _) = _strict_shelter(test_domain)

        shelter.host = guest

        assert _guest_links(regular) == (shelter.id,) * 3
        assert regular.state_.is_changed is False

    def test_removal_clears_the_link_on_the_object_of_each_other_field(
        self, test_domain
    ):
        shelter, (_, regular, host) = _strict_shelter(test_domain)
        shelter.name = "relaxed"

        shelter.guests.pop()

        links = (None, shelter.id, shelter.id)
        assert _guest_links(regular) == links
        assert _guest_links(host) == links
        loaded = _stored(test_domain, shelter)
        assert loaded.guests == []
        assert _titles(loaded.regulars) == ["g"]
        assert loaded.host.title == "g"

    @pytest.mark.parametrize("name", ["guests", "host"])
    @pytest.mark.parametrize("in_block", [False, True], ids=["alone", "atomic_change"])
    @pytest.mark.parametrize("edited", [False, True], ids=["unchanged", "edited"])
    def test_a_failed_removal_restores_the_links_of_every_object(
        self, test_domain, name, in_block, edited
    ):
        shelter, copies = _strict_shelter(test_domain)
        if edited:
            for copy in copies:
                copy.title = "edited"

        with pytest.raises(ValidationError) as exc:
            with atomic_change(shelter) if in_block else nullcontext():
                setattr(shelter, name, [] if name == "guests" else None)
                if in_block:
                    assert None in _guest_links(shelter.regulars[0])

        assert exc.value.messages == {"_entity": ["empty"]}
        assert [shelter.guests[0], shelter.regulars[0], shelter.host] == copies
        for copy in copies:
            assert _guest_links(copy) == (shelter.id,) * 3
            assert copy.shelter is shelter
            assert copy.state_.is_changed is edited

    def test_a_put_back_after_a_failed_removal_leaves_the_object_unchanged(
        self, test_domain
    ):
        shelter, (_, regular, host) = _strict_shelter(test_domain)
        with pytest.raises(ValidationError):
            shelter.guests = []
        shelter.name = "relaxed"
        shelter.host = None
        assert _guest_links(regular) == (shelter.id, shelter.id, None)

        shelter.host = host

        assert _guest_links(regular) == (shelter.id,) * 3
        assert regular.state_.is_changed is False

    def test_a_frozen_link_stays_on_every_object(self, test_domain):
        archive = Archive(name="a")
        scroll = Scroll(title="s", sealed_in=archive.id)
        archive.papers.append(scroll)
        archive.seal = scroll
        loaded = _stored(test_domain, archive)
        kept = loaded.papers[0]
        removed = loaded.seal
        assert kept is not removed

        loaded.seal = None

        assert (removed.sealed_in, kept.sealed_in) == (archive.id, archive.id)
        assert kept.state_.is_changed is False

    def test_a_link_that_takes_no_none_stays_on_every_object(self, test_domain):
        gallery = Gallery(name="g", shown=[Painting(title="p")])
        gallery.shown[0].store_ref = gallery.id
        loaded = _stored(test_domain, gallery)
        kept, removed = loaded.stored[0], loaded.shown[0]
        assert kept is not removed

        loaded.shown.remove(removed)

        assert (removed.gallery_id, kept.gallery_id) == (gallery.id, gallery.id)
        assert kept.state_.is_changed is False
        loaded = _stored(test_domain, loaded)
        assert _titles(loaded.shown) == ["p"]
        assert _titles(loaded.stored) == ["p"]

    @pytest.mark.parametrize("name", ["posts_default", "posts_custom"])
    def test_a_child_put_back_loads_in_both_fields(self, test_domain, name):
        author = _in_both_fields(test_domain)
        other = "posts_custom" if name == "posts_default" else "posts_default"
        kept = getattr(author, other)[0]
        post = getattr(author, name).pop()
        assert None in (kept.author_id, kept.author_uuid)

        post.title = "edited"
        getattr(author, name).append(post)

        assert (kept.author_id, kept.author_uuid) == (author.id, author.id)
        assert kept.author is author
        assert kept.state_.is_changed is False
        loaded = _stored(test_domain, author)
        assert _titles(loaded.posts_default) == ["edited"]
        assert _titles(loaded.posts_custom) == ["edited"]

    @pytest.mark.parametrize("edit_first", [True, False], ids=["before", "between"])
    def test_a_put_back_keeps_an_edit_of_the_other_object(
        self, test_domain, edit_first
    ):
        author = _in_both_fields(test_domain)
        kept = author.posts_custom[0]
        if edit_first:
            kept.title = "edited"
        post = author.posts_default.pop()
        assert kept.author_id is None

        if not edit_first:
            kept.title = "edited"
        author.posts_default.append(post)

        assert kept.state_.is_changed is True
        assert kept.author_id == author.id
        loaded = _stored(test_domain, author)
        assert _titles(loaded.posts_default) == ["edited"]
        assert _titles(loaded.posts_custom) == ["edited"]

    @pytest.mark.parametrize("back", ["same", "copy"])
    def test_a_put_back_after_an_unsaved_add_stores_the_link(self, test_domain, back):
        """The row holds no link to restore, so the save writes it from the returned object."""
        shelter = _relaxed_shelter(test_domain, "regular_at", "host_at")
        shelter.guests.pop()
        shelter = _stored(test_domain, shelter)
        regular, host = shelter.regulars[0], shelter.host
        assert (regular.shelter_id, host.shelter_id) == (None, None)
        returned, kept = (regular, host) if back == "same" else (host, regular)

        shelter.guests.append(regular)
        shelter.guests.remove(regular)
        shelter.guests.append(returned)

        assert returned.state_.is_changed is True
        assert kept.shelter_id == shelter.id
        loaded = _stored(test_domain, shelter)
        assert _titles(loaded.guests) == ["g"]
        assert _titles(loaded.regulars) == ["g"]
        assert loaded.host.title == "g"

    def test_a_put_back_of_one_of_two_cleared_links_leaves_the_object_changed(
        self, test_domain
    ):
        shelter, (guest, regular, _) = _strict_shelter(test_domain)
        shelter.name = "relaxed"
        shelter.guests.pop()
        shelter.host = None
        assert _guest_links(regular) == (None, shelter.id, None)

        shelter.guests.append(guest)

        assert _guest_links(regular) == (shelter.id, shelter.id, None)
        assert regular.state_.is_changed is True
        loaded = _stored(test_domain, shelter)
        assert _titles(loaded.guests) == ["g"]
        assert _titles(loaded.regulars) == ["g"]
        assert loaded.host is None

    def test_a_has_one_child_put_back_loads_in_both_fields(self, test_domain):
        loaded = _with_a_card_of_the_day(test_domain)
        kept, daily = loaded.cards[0], loaded.card_of_the_day
        loaded.card_of_the_day = None
        assert kept.daily_for is None

        loaded.card_of_the_day = daily

        assert kept.daily_for == loaded.id
        assert kept.state_.is_changed is False
        loaded = _stored(test_domain, loaded)
        assert loaded.card_of_the_day.title == "p"
        assert _titles(loaded.cards) == ["p"]

    def test_a_nested_child_stays_in_the_other_field_of_its_parent(self, test_domain):
        part = Part(name="one", a=[Bolt(title="b")])
        machine = Machine(name="m", parts=[part])
        part.a[0].b_of = part.id
        loaded = _stored(test_domain, machine)
        assert loaded.parts[0].a[0] is not loaded.parts[0].b[0]

        loaded.parts[0].a.pop()
        loaded = _stored(test_domain, loaded)

        assert loaded.parts[0].a == []
        assert _titles(loaded.parts[0].b) == ["b"]

    def test_a_nested_child_stays_in_the_field_of_another_parent(self, test_domain):
        one, two = Part(name="one", a=[Bolt(title="b")]), Part(name="two")
        machine = Machine(name="m", parts=[one, two])
        one.a[0].b_of = two.id
        loaded = _stored(test_domain, machine)
        first, second = sorted(loaded.parts, key=lambda part: part.name)
        kept = second.b[0]
        assert kept is not first.a[0]

        first.a.pop()

        assert (kept.part_id, kept.b_of) == (None, second.id)
        assert kept.part is second
        loaded = _stored(test_domain, loaded)
        first, second = sorted(loaded.parts, key=lambda part: part.name)
        assert first.a == []
        assert _titles(second.b) == ["b"]

    def test_a_put_back_keeps_the_other_parent_of_the_kept_object(self, test_domain):
        one, two = Part(name="one", a=[Bolt(title="b")]), Part(name="two")
        one.a[0].b_of = two.id
        loaded = _stored(test_domain, Machine(name="m", parts=[one, two]))
        first, second = sorted(loaded.parts, key=lambda part: part.name)
        kept = second.b[0]
        bolt = first.a.pop()

        first.a.append(bolt)

        assert (kept.part_id, kept.b_of) == (first.id, second.id)
        assert kept.part is second
        assert kept.state_.is_changed is False

    def test_a_removal_keeps_an_edit_that_an_earlier_save_stored(self, test_domain):
        shelter = _relaxed_shelter(test_domain, "regular_at")
        shelter.guests[0].title = "edited"
        test_domain.repository_for(Shelter).add(shelter)

        shelter.guests.pop()
        loaded = _stored(test_domain, shelter)

        assert loaded.guests == []
        assert _titles(loaded.regulars) == ["edited"]

    def test_a_removal_keeps_an_unsaved_edit_of_another_kept_object(self, test_domain):
        shelter = _relaxed_shelter(test_domain, "regular_at", "host_at")
        shelter.regulars[0].title = "edited"

        shelter.guests.pop()
        loaded = _stored(test_domain, shelter)

        assert loaded.guests == []
        assert _titles(loaded.regulars) == ["edited"]
        assert loaded.host.title == "edited"

    def test_a_save_of_the_link_alone_refreshes_the_save_time(self, test_domain):
        board = _with_a_card_of_the_day(test_domain)
        kept = board.card_of_the_day
        before = kept.saved_at
        updated_before = kept.updated_at

        board.cards.pop()
        loaded = _stored(test_domain, board)

        assert kept.saved_at > before
        assert kept.updated_at > updated_before
        assert loaded.card_of_the_day.saved_at == kept.saved_at
        assert loaded.card_of_the_day.updated_at == kept.updated_at
        assert kept.state_.is_changed is False

    def test_a_save_of_the_link_alone_runs_the_invariants_on_the_save_time(
        self, test_domain
    ):
        board = _with_a_card_of_the_day(test_domain)
        kept = board.card_of_the_day
        before = kept.saved_at
        board.closed_at = before
        board.cards.pop()

        with pytest.raises(ValidationError) as exc:
            test_domain.repository_for(Board).add(board)

        assert exc.value.messages == {"_entity": ["closed"]}
        assert kept.saved_at == before
        assert kept.state_.is_changed is True
        stored = test_domain.repository_for(Board).get(board.id)
        assert _titles(stored.cards) == ["p"]
        assert stored.card_of_the_day.saved_at == before

    def test_a_retry_after_a_failed_save_of_the_link_keeps_a_stored_edit(
        self, test_domain, monkeypatch
    ):
        board = _with_a_card_of_the_day(test_domain)
        board.cards[0].title = "edited"
        test_domain.repository_for(Board).add(board)
        board.cards.pop()
        save = DAO.save

        def refuse_card(dao, entity, **kwargs):
            if type(entity) is Card:
                raise RuntimeError("write failed")
            return save(dao, entity, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(DAO, "save", refuse_card)
            with pytest.raises(RuntimeError, match="write failed"):
                test_domain.repository_for(Board).add(board)
        loaded = _stored(test_domain, board)

        assert loaded.cards == []
        assert loaded.card_of_the_day.title == "edited"

    def test_a_child_moved_from_a_list_to_a_has_one_stays_in_the_third_field(
        self, test_domain
    ):
        shelter = _relaxed_shelter(test_domain, "regular_at")
        guest, regular = shelter.guests[0], shelter.regulars[0]

        shelter.guests.pop()
        shelter.host = guest

        assert _guest_links(regular) == (None, shelter.id, shelter.id)
        loaded = _stored(test_domain, shelter)
        assert loaded.guests == []
        assert _titles(loaded.regulars) == ["g"]
        assert loaded.host.title == "g"

    def test_a_child_moved_to_another_parent_stays_in_the_third_field(
        self, test_domain
    ):
        one, two = Part(name="one", main=Bolt(title="b")), Part(name="two")
        one.main.b_of = two.id
        loaded = _stored(test_domain, Machine(name="m", parts=[one, two]))
        first, second = sorted(loaded.parts, key=lambda part: part.name)
        bolt = first.main
        assert second.b[0] is not bolt

        first.main = None
        second.main = bolt
        loaded = _stored(test_domain, loaded)

        first, second = sorted(loaded.parts, key=lambda part: part.name)
        assert first.main is None
        assert second.main.title == "b"
        assert _titles(second.b) == ["b"]

    def test_a_put_back_after_a_rollback_keeps_the_edit_of_the_child(self, test_domain):
        shelter = _relaxed_shelter(test_domain, "regular_at")
        guest = shelter.guests.pop()
        uow = UnitOfWork()
        uow.start()
        test_domain.repository_for(Shelter).add(shelter)
        uow.rollback()

        guest.title = "edited"
        shelter.guests.append(guest)
        loaded = _stored(test_domain, shelter)

        assert _titles(loaded.guests) == ["edited"]
        assert _titles(loaded.regulars) == ["edited"]

    def test_a_put_back_after_a_rollback_keeps_the_edit_of_the_kept_object(
        self, test_domain
    ):
        shelter = _relaxed_shelter(test_domain, "regular_at")
        uow = UnitOfWork()
        uow.start()
        shelter.regulars[0].title = "edited"
        test_domain.repository_for(Shelter).add(shelter)
        guest = shelter.guests.pop()
        uow.rollback()

        shelter.guests.append(guest)
        loaded = _stored(test_domain, shelter)

        assert _titles(loaded.guests) == ["edited"]
        assert _titles(loaded.regulars) == ["edited"]

    def test_a_child_of_two_parent_classes_stays_in_the_other_field(self, test_domain):
        fleet = Fleet(trucks=[Truck(name="t", tyres=[Tyre(title="x")])])
        fleet.trucks[0].tyres[0].spare_of = fleet.id
        loaded = _stored(test_domain, fleet)
        assert _titles(loaded.spares) == ["x"]

        loaded.trucks[0].tyres.pop()
        loaded = _stored(test_domain, loaded)

        assert loaded.trucks[0].tyres == []
        assert _titles(loaded.spares) == ["x"]

    def test_removal_from_the_fields_of_two_parent_classes_leaves_the_third(
        self, test_domain
    ):
        fleet = Fleet(trucks=[Truck(name="t", tyres=[Tyre(title="x")])])
        tyre = fleet.trucks[0].tyres[0]
        tyre.spare_of = tyre.winter_of = fleet.id
        loaded = _stored(test_domain, fleet)

        loaded.trucks[0].tyres.pop()
        loaded.spares.pop()
        loaded = _stored(test_domain, loaded)

        assert loaded.trucks[0].tyres == []
        assert loaded.spares == []
        assert _titles(loaded.winter_tyres) == ["x"]

    def test_a_removal_reaches_the_object_below_a_removed_parent(self, test_domain):
        one, two = Part(name="one", a=[Bolt(title="b")]), Part(name="two")
        one.a[0].b_of = two.id
        loaded = _stored(test_domain, Machine(name="m", parts=[one, two]))
        first, second = sorted(loaded.parts, key=lambda part: part.name)
        assert _titles(second.b) == ["b"]

        loaded.parts.remove(second)
        first.a.pop()
        loaded.parts.append(second)
        loaded = _stored(test_domain, loaded)

        first, second = sorted(loaded.parts, key=lambda part: part.name)
        assert first.a == []
        assert _titles(second.b) == ["b"]

    @pytest.mark.parametrize("name", ["guests", "host"])
    def test_a_failed_put_back_leaves_the_link_cleared(self, test_domain, name):
        shelter, (guest, regular, host) = _strict_shelter(test_domain)
        shelter.name = "relaxed"
        shelter.guests.pop()
        shelter.host = None

        with pytest.raises(ValidationError):
            with atomic_change(shelter):
                if name == "guests":
                    shelter.guests.append(guest)
                else:
                    shelter.host = host
                assert _guest_links(regular) != (None, shelter.id, None)
                shelter.name = "strict"

        assert _guest_links(regular) == (None, shelter.id, None)
        assert regular.state_.is_changed is True

    @pytest.mark.parametrize("name", ["guests", "host"])
    def test_a_put_back_that_an_invariant_refuses_leaves_the_link_cleared(
        self, test_domain, name
    ):
        shelter = _relaxed_shelter(test_domain, "regular_at", "host_at")
        guest, regular, host = shelter.guests[0], shelter.regulars[0], shelter.host
        shelter.guests.pop()
        shelter.host = None
        shelter.name = "closed"

        with pytest.raises(ValidationError) as exc:
            if name == "guests":
                shelter.guests.append(guest)
            else:
                shelter.host = host

        assert exc.value.messages == {"_entity": ["closed"]}
        assert _guest_links(regular) == (None, shelter.id, None)
        assert regular.state_.is_changed is True

    @pytest.mark.parametrize("first", ["guests", "host"])
    def test_a_put_back_of_both_links_leaves_the_object_unchanged(
        self, test_domain, first
    ):
        shelter = _relaxed_shelter(test_domain, "regular_at", "host_at")
        guest, regular, host = shelter.guests[0], shelter.regulars[0], shelter.host
        shelter.guests.pop()
        shelter.host = None

        if first == "guests":
            shelter.guests.append(guest)
        shelter.host = host
        if first == "host":
            assert regular.state_.is_changed is True
            shelter.guests.append(guest)

        assert _guest_links(regular) == (shelter.id,) * 3
        assert regular.state_.is_changed is False

    def test_a_put_back_after_a_failed_change_leaves_the_object_unchanged(
        self, test_domain
    ):
        shelter = _relaxed_shelter(test_domain, "regular_at", "host_at")
        regular = shelter.regulars[0]
        guest = shelter.guests.pop()
        with pytest.raises(ValidationError):
            shelter.name = "strict"
        assert (shelter.name, regular.shelter_id) == ("relaxed", None)

        shelter.guests.append(guest)

        assert regular.shelter_id == shelter.id
        assert regular.state_.is_changed is False

    def test_a_put_back_after_a_save_and_a_second_removal_keeps_the_edit(
        self, test_domain
    ):
        shelter = _relaxed_shelter(test_domain, "regular_at", "host_at")
        regular, host = shelter.regulars[0], shelter.host
        shelter.guests.pop()
        test_domain.repository_for(Shelter).add(shelter)

        shelter.host = None
        host.title = "edited"
        shelter.host = host

        assert regular.state_.is_changed is False
        loaded = _stored(test_domain, shelter)
        assert loaded.guests == []
        assert loaded.host.title == "edited"
        assert _titles(loaded.regulars) == ["edited"]

    def test_a_put_back_keeps_a_link_edited_to_another_parent(self, test_domain):
        author = _in_both_fields(test_domain)
        kept = author.posts_custom[0]
        kept.author_id = "another"
        post = author.posts_default.pop()

        author.posts_default.append(post)

        assert kept.author_id == "another"

    def test_a_removal_leaves_the_second_shared_child_in_both_fields(self, test_domain):
        author = Author(
            name="a", posts_default=[BlogPost(title="p"), BlogPost(title="q")]
        )
        for post in author.posts_default:
            post.author_uuid = author.id
        author = _stored(test_domain, author)
        removed = next(post for post in author.posts_default if post.title == "p")
        other = next(post for post in author.posts_custom if post.title == "q")

        author.posts_default.remove(removed)

        assert (other.author_id, other.author_uuid) == (author.id, author.id)
        assert other.state_.is_changed is False
        loaded = _stored(test_domain, author)
        assert _titles(loaded.posts_default) == ["q"]
        assert sorted(_titles(loaded.posts_custom)) == ["p", "q"]

    def test_a_removal_leaves_a_child_of_another_type_with_the_same_identity(
        self, test_domain
    ):
        shelter = Shelter(
            name="relaxed",
            guests=[Guest(id="1", title="g")],
            pets=[Pet(id="1", title="p")],
        )
        shelter.guests[0].regular_at = shelter.id
        shelter = _stored(test_domain, shelter)
        pet = shelter.pets[0]

        shelter.guests.pop()

        assert (pet.shelter_id, pet.state_.is_changed) == (shelter.id, False)
        loaded = _stored(test_domain, shelter)
        assert _titles(loaded.pets) == ["p"]
        assert _titles(loaded.regulars) == ["g"]

    def test_a_move_to_a_has_one_keeps_an_edit_that_an_earlier_save_stored(
        self, test_domain
    ):
        shelter = _relaxed_shelter(test_domain, "regular_at")
        guest = shelter.guests[0]
        shelter.regulars[0].title = "edited"
        test_domain.repository_for(Shelter).add(shelter)

        shelter.guests.pop()
        shelter.host = guest
        loaded = _stored(test_domain, shelter)

        assert loaded.guests == []
        assert loaded.host.title == "edited"
        assert _titles(loaded.regulars) == ["edited"]

    def test_a_move_to_a_list_keeps_an_edit_that_an_earlier_save_stored(
        self, test_domain
    ):
        shelter = Shelter(name="relaxed", host=Guest(title="g"))
        shelter.host.regular_at = shelter.id
        shelter = _stored(test_domain, shelter)
        guest = shelter.host
        shelter.regulars[0].title = "edited"
        test_domain.repository_for(Shelter).add(shelter)

        shelter.host = None
        shelter.guests.append(guest)
        loaded = _stored(test_domain, shelter)

        assert loaded.host is None
        assert _titles(loaded.guests) == ["edited"]
        assert _titles(loaded.regulars) == ["edited"]

    def test_a_removal_reaches_the_object_that_a_has_one_removed(self, test_domain):
        shelter = _relaxed_shelter(test_domain, "regular_at", "host_at")
        host = shelter.host
        shelter.host = None
        shelter.guests.pop()
        assert _guest_links(host) == (None, shelter.id, None)

        host.title = "edited"
        shelter.host = host
        loaded = _stored(test_domain, shelter)

        assert loaded.guests == []
        assert loaded.host.title == "edited"

    def test_an_object_that_loses_its_last_link_has_no_parent(self, test_domain):
        shelter = _relaxed_shelter(test_domain, "host_at")
        host = shelter.host
        shelter.host = None
        assert host.shelter is shelter

        shelter.guests.pop()

        assert _guest_links(host) == (None, None, None)
        assert host.shelter is None

    def test_a_frozen_link_put_back_keeps_an_edit_that_an_earlier_save_stored(
        self, test_domain
    ):
        archive = Archive(name="a")
        scroll = Scroll(title="s", sealed_in=archive.id)
        archive.papers.append(scroll)
        archive.seal = scroll
        loaded = _stored(test_domain, archive)
        sealed = loaded.seal
        loaded.papers[0].title = "edited"
        test_domain.repository_for(Archive).add(loaded)

        loaded.seal = None
        loaded.seal = sealed
        loaded = _stored(test_domain, loaded)

        assert loaded.seal.title == "edited"
        assert _titles(loaded.papers) == ["edited"]

    def test_a_child_added_after_a_save_links_every_object(self, test_domain):
        one, two = Part(name="one", a=[Bolt(title="b")]), Part(name="two")
        one.a[0].b_of = two.id
        loaded = _stored(test_domain, Machine(name="m", parts=[one, two]))
        first, second = sorted(loaded.parts, key=lambda part: part.name)
        kept = second.b[0]
        bolt = first.a.pop()
        second.a.append(bolt)

        assert (kept.part_id, kept.b_of) == (second.id, second.id)

    def test_a_has_one_put_back_keeps_an_edit_that_an_earlier_save_stored(
        self, test_domain
    ):
        board = _with_a_card_of_the_day(test_domain)
        daily = board.card_of_the_day
        board.cards[0].title = "edited"
        test_domain.repository_for(Board).add(board)

        board.card_of_the_day = None
        board.card_of_the_day = daily
        loaded = _stored(test_domain, board)

        assert loaded.card_of_the_day.title == "edited"
        assert _titles(loaded.cards) == ["edited"]

    def test_a_link_that_takes_no_none_put_back_keeps_a_stored_edit(self, test_domain):
        gallery = Gallery(name="g", shown=[Painting(title="p")])
        gallery.shown[0].store_ref = gallery.id
        loaded = _stored(test_domain, gallery)
        painting = loaded.shown[0]
        loaded.stored[0].title = "edited"
        test_domain.repository_for(Gallery).add(loaded)

        loaded.shown.remove(painting)
        loaded.shown.append(painting)
        loaded = _stored(test_domain, loaded)

        assert _titles(loaded.shown) == ["edited"]
        assert _titles(loaded.stored) == ["edited"]


class Billboard(Aggregate):
    # An annotated field refuses a child that another field holds, so these fields
    # use ``HasMany`` and ``HasOne``.
    notices = HasMany("Notice")
    notice_of_the_day = HasOne("Notice", via="daily_for")


class Notice(Entity, part_of=Billboard):
    title: str | None = None
    daily_for: str | None = None


class Festival(Aggregate):
    name: str | None = None
    # The ``HasOne`` comes before the lists on purpose.
    headliner = HasOne("Act", via="headlines")
    acts = HasMany("Act")
    encores = HasMany("Act", via="encore_for")
    extras = HasMany("Act", via="extra_for")
    closer = HasOne("Act", via="closes")


class Act(Entity, part_of=Festival):
    name: str | None = None
    headlines: str | None = None
    encore_for: str | None = None
    extra_for: str | None = None
    closes: str | None = None
    members = HasMany("Member")


class Member(Entity, part_of=Act):
    name: str | None = None


class Marina(Aggregate):
    vessels = HasMany("Vessel")
    yachts = HasMany("Yacht", via="yacht_marina")


class Vessel(Entity, part_of=Marina):
    marina_id: str | None = None
    name: str | None = None


class Yacht(Vessel, part_of=Marina):
    yacht_marina: str | None = None


class Recipe(Aggregate):
    steps = HasMany("Step")
    first_step = HasOne("Step", via="first_of")


class Step(Entity, part_of=Recipe):
    name: str | None = None
    first_of: str | None = None
    variant = Reference("Variant")
    alternative = HasOne("Variant")


class Variant(Entity, part_of=Step):
    name: str | None = None
    first = HasOne("Step")


def _by_append(parent, name, child):
    getattr(parent, name).append(child)


def _by_extend(parent, name, child):
    getattr(parent, name).extend([child])


def _by_assignment(parent, name, child):
    setattr(parent, name, [child])


def _held(parent, name):
    """Return the children that ``name`` holds as a list, for either kind of field."""
    value = getattr(parent, name)
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _put(parent, name, child):
    if name == "headliner":
        parent.headliner = child
    else:
        getattr(parent, name).append(child)


def _rows(test_domain, element):
    return test_domain.repository_for(element)._dao.query.all().items


@pytest.fixture
def writes(monkeypatch):
    """Count the writes of each child, by the child's title or name."""
    counts = Counter()
    persist_child = Repository._persist_child

    def record(repo, child_cls, item):
        counts[getattr(item, "title", None) or item.name] += 1
        persist_child(repo, child_cls, item)

    monkeypatch.setattr(Repository, "_persist_child", record)
    return counts


BOTH_ORDERS = pytest.mark.parametrize(
    ("first", "second"),
    [("posts_default", "posts_custom"), ("posts_custom", "posts_default")],
)


class TestSaveOfAChildInTwoFields:
    """A child object that two fields of its parent hold has one row, written once (#3170)."""

    def _register_festival(self, test_domain):
        for element in (Festival, Act, Member):
            test_domain.register(element)
        test_domain.init(traverse=False)

    def _festival_with_an_act_in_two_lists(self, test_domain):
        """Return a stored festival whose lists ``acts`` and ``encores`` each hold their own object of one act."""
        self._register_festival(test_domain)
        act = Act(name="act")
        festival = _stored(test_domain, Festival(acts=[act], encores=[act]))
        assert festival.acts[0] is not festival.encores[0]
        assert festival.acts[0].id == festival.encores[0].id
        return festival

    def _assert_in_both(self, test_domain, loaded):
        for name in ("posts_default", "posts_custom"):
            [post] = getattr(loaded, name)
            assert post.title == "p"
            assert post.author_id == post.author_uuid == loaded.id
        assert len(_rows(test_domain, BlogPost)) == 1

    @BOTH_ORDERS
    def test_a_new_child_is_inserted_once(self, test_domain, writes, first, second):
        author = Author(name="a")
        post = BlogPost(title="p")
        getattr(author, first).append(post)
        getattr(author, second).append(post)

        loaded = _stored(test_domain, author)

        self._assert_in_both(test_domain, loaded)
        assert writes == {"p": 1}

    @BOTH_ORDERS
    @pytest.mark.parametrize("put", [_by_append, _by_extend, _by_assignment])
    def test_a_stored_child_is_updated_once(
        self, test_domain, writes, put, first, second
    ):
        author = _stored(
            test_domain, Author(name="a", **{first: [BlogPost(title="p")]})
        )
        version = author._version
        writes.clear()

        put(author, second, getattr(author, first)[0])
        loaded = _stored(test_domain, author)

        self._assert_in_both(test_domain, loaded)
        assert writes == {"p": 1}
        assert loaded._version == version + 1

    def test_a_later_save_writes_nothing(self, test_domain, writes):
        author = Author(name="a", posts_default=[BlogPost(title="p")])
        author.posts_custom.append(author.posts_default[0])
        _stored(test_domain, author)
        writes.clear()

        loaded = _stored(test_domain, author)

        self._assert_in_both(test_domain, loaded)
        assert writes == {}

    def test_a_child_in_a_list_and_a_has_one_is_inserted_once(
        self, test_domain, writes
    ):
        test_domain.register(Billboard)
        test_domain.register(Notice)
        test_domain.init(traverse=False)
        billboard = Billboard(notices=[Notice(title="p")])
        billboard.notice_of_the_day = billboard.notices[0]

        loaded = _stored(test_domain, billboard)

        assert _titles(loaded.notices) == ["p"]
        assert loaded.notice_of_the_day.title == "p"
        assert len(_rows(test_domain, Notice)) == 1
        assert writes == {"p": 1}

    @pytest.mark.parametrize("stored", [False, True], ids=["new", "stored"])
    @pytest.mark.parametrize(
        ("first", "second"), list(permutations(["headliner", "acts", "encores"], 2))
    )
    def test_every_pair_of_fields_writes_the_child_and_its_own_child_once(
        self, test_domain, writes, first, second, stored
    ):
        self._register_festival(test_domain)
        festival = Festival(name="f")
        _put(festival, first, Act(name="act", members=[Member(name="member")]))
        if stored:
            festival = _stored(test_domain, festival)
            writes.clear()

        _put(festival, second, _held(festival, first)[0])
        loaded = _stored(test_domain, festival)

        for name in ("headliner", "acts", "encores"):
            expected = ["act"] if name in (first, second) else []
            assert [act.name for act in _held(loaded, name)] == expected
        assert [m.name for m in _held(loaded, second)[0].members] == ["member"]
        assert len(_rows(test_domain, Act)) == 1
        assert len(_rows(test_domain, Member)) == 1
        assert writes == ({"act": 1} if stored else {"act": 1, "member": 1})

    @BOTH_ORDERS
    def test_an_edit_made_with_the_add_is_stored(self, test_domain, first, second):
        author = _stored(
            test_domain, Author(name="a", **{first: [BlogPost(title="old")]})
        )
        post = getattr(author, first)[0]

        getattr(author, second).append(post)
        post.title = "p"

        self._assert_in_both(test_domain, _stored(test_domain, author))

    @BOTH_ORDERS
    def test_a_child_then_removed_from_the_first_field_loads_in_the_second_only(
        self, test_domain, first, second
    ):
        author = _stored(
            test_domain, Author(name="a", **{first: [BlogPost(title="p")]})
        )
        post = getattr(author, first)[0]

        getattr(author, second).append(post)
        getattr(author, first).remove(post)
        loaded = _stored(test_domain, author)

        assert getattr(loaded, first) == []
        assert _titles(getattr(loaded, second)) == ["p"]
        assert len(_rows(test_domain, BlogPost)) == 1

    @BOTH_ORDERS
    def test_another_object_with_the_identity_of_a_held_child_is_refused(
        self, test_domain, first, second
    ):
        author = _stored(
            test_domain, Author(name="a", **{first: [BlogPost(title="p")]})
        )
        copy = BlogPost(id=getattr(author, first)[0].id, title="other")
        getattr(author, second).append(copy)

        with pytest.raises(ValidationError, match="is already present"):
            test_domain.repository_for(Author).add(author)

        assert _titles(_rows(test_domain, BlogPost)) == ["p"]

    @pytest.mark.parametrize("stored", [False, True], ids=["new", "stored"])
    def test_a_retry_after_a_failed_save_stores_one_row_and_both_links(
        self, test_domain, monkeypatch, stored
    ):
        author = Author(name="a", posts_default=[BlogPost(title="p")])
        if stored:
            author = _stored(test_domain, author)
        author.posts_custom.append(author.posts_default[0])
        author.posts_custom.append(BlogPost(title="last"))
        persist_child = Repository._persist_child

        def fail_on_last(repo, child_cls, item):
            if item.title == "last":
                raise RuntimeError("save failed")
            persist_child(repo, child_cls, item)

        with monkeypatch.context() as patch:
            patch.setattr(Repository, "_persist_child", fail_on_last)
            with pytest.raises(RuntimeError, match="save failed"):
                test_domain.repository_for(Author).add(author)

        loaded = _stored(test_domain, author)

        assert _titles(loaded.posts_default) == ["p"]
        assert sorted(_titles(loaded.posts_custom)) == ["last", "p"]
        assert len(_rows(test_domain, BlogPost)) == 2

    @pytest.mark.parametrize(
        ("added", "edited"), [("acts", "encores"), ("encores", "acts")]
    )
    def test_an_add_of_one_object_keeps_the_edit_of_the_other_object(
        self, test_domain, added, edited
    ):
        festival = self._festival_with_an_act_in_two_lists(test_domain)

        festival.extras.append(getattr(festival, added)[0])
        getattr(festival, edited)[0].name = "edited"
        loaded = _stored(test_domain, festival)

        for name in ("acts", "encores", "extras"):
            assert [act.name for act in getattr(loaded, name)] == ["edited"]
        assert len(_rows(test_domain, Act)) == 1

    def test_an_add_of_one_object_keeps_the_removal_of_the_other_object(
        self, test_domain
    ):
        festival = self._festival_with_an_act_in_two_lists(test_domain)

        festival.extras.append(festival.encores[0])
        festival.acts.remove(festival.acts[0])
        loaded = _stored(test_domain, festival)

        assert loaded.acts == []
        assert [act.name for act in loaded.encores] == ["act"]
        assert [act.name for act in loaded.extras] == ["act"]

    @pytest.mark.parametrize(
        ("name", "other"), [("acts", "encores"), ("encores", "acts")]
    )
    def test_a_child_removed_and_saved_can_be_added_to_the_same_field_again(
        self, test_domain, name, other
    ):
        festival = self._festival_with_an_act_in_two_lists(test_domain)
        act = getattr(festival, name)[0]
        getattr(festival, name).remove(act)
        test_domain.repository_for(Festival).add(festival)

        getattr(festival, name).append(act)
        loaded = _stored(test_domain, festival)

        assert [act.name for act in getattr(loaded, name)] == ["act"]
        assert [act.name for act in getattr(loaded, other)] == ["act"]
        assert len(_rows(test_domain, Act)) == 1

    @pytest.mark.parametrize("stored", [False, True], ids=["new", "stored"])
    def test_a_child_that_replaces_a_has_one_child_is_written_once(
        self, test_domain, writes, stored
    ):
        self._register_festival(test_domain)
        festival = Festival(closer=Act(name="old"))
        if stored:
            festival.encores.append(Act(name="act"))
        festival = _stored(test_domain, festival)
        writes.clear()

        act = festival.encores[0] if stored else Act(name="act")
        festival.acts.append(act)
        festival.closer = act
        loaded = _stored(test_domain, festival)

        assert [act.name for act in loaded.acts] == ["act"]
        assert loaded.closer.name == "act"
        assert [act.name for act in _rows(test_domain, Act)] == ["act"]
        assert writes == {"act": 1}

    def test_a_child_moved_from_one_list_to_two_is_written_once(
        self, test_domain, writes
    ):
        self._register_festival(test_domain)
        festival = _stored(test_domain, Festival(acts=[Act(name="act")]))
        writes.clear()

        act = festival.acts[0]
        festival.acts.remove(act)
        festival.encores.append(act)
        festival.extras.append(act)
        loaded = _stored(test_domain, festival)

        assert loaded.acts == []
        assert [act.name for act in loaded.encores] == ["act"]
        assert [act.name for act in loaded.extras] == ["act"]
        assert writes == {"act": 1}

    @pytest.mark.parametrize("stored", [False, True], ids=["new", "stored"])
    def test_a_child_in_two_fields_of_a_nested_entity_is_written_once(
        self, test_domain, writes, stored
    ):
        for element in (Machine, Part, Bolt):
            test_domain.register(element)
        test_domain.init(traverse=False)
        machine = Machine(parts=[Part(name="part", a=[Bolt(title="bolt")])])
        if stored:
            machine = _stored(test_domain, machine)
            writes.clear()

        machine.parts[0].b.append(machine.parts[0].a[0])
        loaded = _stored(test_domain, machine)

        assert _titles(loaded.parts[0].a) == _titles(loaded.parts[0].b) == ["bolt"]
        assert writes["bolt"] == 1
        assert len(_rows(test_domain, Bolt)) == 1

    def test_a_child_that_another_entity_still_holds_is_refused(self, test_domain):
        self._register_festival(test_domain)
        first = Act(name="first", members=[Member(name="member")])
        festival = Festival(acts=[first, Act(name="second")])
        festival = _stored(test_domain, festival)
        acts = {act.name: act for act in festival.acts}

        acts["second"].members.append(acts["first"].members[0])

        with pytest.raises(ValidationError, match="is already present"):
            test_domain.repository_for(Festival).add(festival)

    def test_a_child_in_fields_of_two_classes_is_stored_in_each_table(
        self, test_domain
    ):
        for element in (Marina, Vessel, Yacht):
            test_domain.register(element)
        test_domain.init(traverse=False)
        yacht = Yacht(name="yacht")

        loaded = _stored(test_domain, Marina(vessels=[yacht], yachts=[yacht]))

        assert [vessel.name for vessel in loaded.vessels] == ["yacht"]
        assert [yacht.name for yacht in loaded.yachts] == ["yacht"]

    def test_a_has_one_child_that_a_failed_save_stored_can_be_added_to_a_list(
        self, test_domain, monkeypatch
    ):
        """The provider keeps the rows it wrote before the failure."""
        self._register_festival(test_domain)
        closer = Act(name="act", members=[Member(name="last")])
        festival = Festival(closer=closer)
        provider_cls = type(test_domain.databases["default"])
        persist_child = Repository._persist_child

        def fail_on_member(repo, child_cls, item):
            if item.name == "last":
                raise RuntimeError("save failed")
            persist_child(repo, child_cls, item)

        with monkeypatch.context() as patch:
            patch.setattr(
                provider_cls, "capabilities", DatabaseCapabilities.BASIC_STORAGE
            )
            patch.setattr(MemorySession, "rollback", MemorySession.commit)
            patch.setattr(Repository, "_persist_child", fail_on_member)
            with pytest.raises(RuntimeError, match="save failed"):
                test_domain.repository_for(Festival).add(festival)
        assert [act.name for act in _rows(test_domain, Act)] == ["act"]

        festival.acts.append(festival.closer)
        loaded = _stored(test_domain, festival)

        assert loaded.closer.name == "act"
        assert [act.name for act in loaded.acts] == ["act"]
        assert len(_rows(test_domain, Act)) == 1

    def test_a_has_one_child_assigned_again_with_the_add_is_written_once(
        self, test_domain, writes
    ):
        self._register_festival(test_domain)
        festival = _stored(test_domain, Festival(closer=Act(name="act")))
        writes.clear()

        act = festival.closer
        festival.acts.append(act)
        act.name = "edited"
        festival.closer = act
        assert festival._temp_cache["closer"].change == "UPDATED"
        loaded = _stored(test_domain, festival)

        assert [act.name for act in loaded.acts] == ["edited"]
        assert loaded.closer.name == "edited"
        assert writes == {"edited": 1}

    def test_a_child_from_inside_the_has_one_child_it_replaces_is_written_once(
        self, test_domain, writes
    ):
        for element in (Recipe, Step, Variant):
            test_domain.register(element)
        test_domain.init(traverse=False)
        variant = Variant(name="variant", first=Step(name="inner"))
        recipe = Recipe(first_step=Step(name="outer", alternative=variant))
        recipe = _stored(test_domain, recipe)
        writes.clear()

        inner = recipe.first_step.alternative.first
        recipe.steps.append(inner)
        recipe.first_step = inner
        loaded = _stored(test_domain, recipe)

        assert [step.name for step in loaded.steps] == ["inner"]
        assert loaded.first_step.name == "inner"
        assert writes == {"inner": 1}
