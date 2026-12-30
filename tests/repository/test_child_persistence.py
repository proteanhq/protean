from collections import Counter

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from protean.core.repository import BaseRepository
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import (
    ObjectNotFoundError,
    TransactionError,
    ValidationError,
)
from protean.utils.globals import current_domain, current_uow
from tests.shared import provider_adapter

from .child_entities import (
    Bottle,
    Chair,
    Comment,
    Crate,
    Hall,
    Member,
    Post,
    PostMeta,
    Room,
    Seat,
    Team,
    Wagon,
    Wheel,
)
from .foreign_keys import recreate_with_foreign_key


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Post)
    test_domain.register(PostMeta)
    test_domain.register(Comment)
    test_domain.register(Team)
    test_domain.register(Member)
    test_domain.register(Room)
    test_domain.register(Seat)
    test_domain.register(Wagon)
    test_domain.register(Wheel)
    test_domain.register(Crate)
    test_domain.register(Bottle)
    test_domain.register(Hall)
    test_domain.register(Chair)
    test_domain.init(traverse=False)


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestHasOnePersistence:
    @pytest.fixture
    def persisted_post(self, test_domain):
        return test_domain.repository_for(Post).add(
            Post(title="Test Post", slug="test-post", content="Do Re Mi Fa")
        )

    def test_that_has_one_entity_can_be_added(self, persisted_post):
        post_repo = current_domain.repository_for(Post)

        meta = PostMeta(likes=1)
        persisted_post.post_meta = meta

        post_repo.add(persisted_post)

        refreshed_post = post_repo.get(persisted_post.id)
        assert refreshed_post is not None
        assert refreshed_post.post_meta is not None
        assert isinstance(refreshed_post.post_meta, PostMeta)
        assert refreshed_post.post_meta == meta

    def test_that_adding_another_has_one_entity_replaces_existing_child(
        self, persisted_post
    ):
        post_repo = current_domain.repository_for(Post)

        meta1 = PostMeta(likes=1)
        meta2 = PostMeta(likes=2)
        persisted_post.post_meta = meta1

        post_repo.add(persisted_post)

        post_to_alter = post_repo.get(persisted_post.id)
        post_to_alter.post_meta = meta2

        post_repo.add(post_to_alter)

        refreshed_post = post_repo.get(persisted_post.id)

        assert refreshed_post is not None
        assert refreshed_post.post_meta is not None
        assert isinstance(refreshed_post.post_meta, PostMeta)
        assert refreshed_post.post_meta == meta2

    def test_that_a_has_one_entity_can_be_removed(self, persisted_post):
        post_repo = current_domain.repository_for(Post)

        meta = PostMeta(likes=1)
        persisted_post.post_meta = meta

        post_repo.add(persisted_post)

        post_to_alter = post_repo.get(persisted_post.id)
        post_to_alter.post_meta = None

        post_repo.add(post_to_alter)

        refreshed_post = post_repo.get(persisted_post.id)
        assert refreshed_post is not None
        assert refreshed_post.post_meta is None


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestHasManyPersistence:
    @pytest.fixture
    def persisted_post(self, test_domain):
        post = test_domain.repository_for(Post).add(
            Post(title="Test Post", slug="test-post", content="Do Re Mi Fa")
        )
        return post

    def test_that_a_has_many_entity_can_be_added(self, persisted_post):
        post_repo = current_domain.repository_for(Post)

        comment = Comment(content="So La Ti Do")
        persisted_post.comments.append(comment)

        post_repo.add(persisted_post)

        refreshed_post = post_repo.get(persisted_post.id)
        assert refreshed_post is not None
        assert refreshed_post.comments is not None
        assert comment.id in [comment.id for comment in refreshed_post.comments]

    def test_that_multiple_has_many_entities_can_be_added(self, persisted_post):
        post_repo = current_domain.repository_for(Post)

        comment1 = Comment(content="So La Ti Do")
        comment2 = Comment(content="Do Re Mi Fa")
        persisted_post.comments.append(comment1)
        persisted_post.comments.append(comment2)

        post_repo.add(persisted_post)

        refreshed_post = post_repo.get(persisted_post.id)
        assert refreshed_post is not None
        assert refreshed_post.comments is not None
        assert len(refreshed_post.comments) == 2
        assert all(
            comment in list(refreshed_post.comments) for comment in [comment1, comment2]
        )

    def test_that_a_has_many_entity_can_be_removed(self, persisted_post):
        post_repo = current_domain.repository_for(Post)

        comment = Comment(content="So La Ti Do")
        persisted_post.comments.append(comment)

        post_repo.add(persisted_post)

        post_to_alter = post_repo.get(persisted_post.id)
        post_to_alter.comments.remove(comment)

        post_repo.add(post_to_alter)

        refreshed_post = post_repo.get(persisted_post.id)
        assert refreshed_post is not None
        assert refreshed_post.comments is not None
        assert len(refreshed_post.comments) == 0

    def test_that_a_has_many_entity_can_be_removed_from_among_many(
        self, persisted_post
    ):
        post_repo = current_domain.repository_for(Post)

        comment1 = Comment(content="So La Ti Do")
        comment2 = Comment(content="Do Re Mi Fa")
        persisted_post.comments.append(comment1)
        persisted_post.comments.append(comment2)

        post_repo.add(persisted_post)

        post_to_alter = post_repo.get(persisted_post.id)
        post_to_alter.comments.remove(comment1)

        post_repo.add(post_to_alter)

        refreshed_post = post_repo.get(persisted_post.id)
        assert refreshed_post is not None
        assert refreshed_post.comments is not None
        assert len(refreshed_post.comments) == 1
        assert comment2.id in [comment.id for comment in refreshed_post.comments]


def _edit(post, comment):
    comment.content = "changed"


def _edit_then_add(post, comment):
    comment.content = "changed"
    post.add_comments(comment)


def _remove_then_edit_then_add(post, comment):
    post.remove_comments(comment)
    comment.content = "changed"
    post.add_comments(comment)


def _writes_of_save(monkeypatch, repo, aggregate):
    """Save ``aggregate``, and return the count of child writes per child identity."""
    writes = Counter()
    persist_child = BaseRepository._persist_child

    def record(child_repo, child_cls, item):
        writes[item.id] += 1
        persist_child(child_repo, child_cls, item)

    with monkeypatch.context() as patch:
        patch.setattr(BaseRepository, "_persist_child", record)
        repo.add(aggregate)
    return writes


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestHasManyWriteCount:
    @pytest.mark.parametrize(
        "change", [_edit, _edit_then_add, _remove_then_edit_then_add]
    )
    def test_an_edited_child_is_written_once(self, test_domain, monkeypatch, change):
        """A save writes an edited stored child once, whether or not it is added again (#3062)."""
        post_repo = test_domain.repository_for(Post)
        post = Post(title="Test Post", slug="test-post", content="Do Re Mi Fa")
        post.add_comments(Comment(content="original"))
        post_repo.add(post)

        post = post_repo.get(post.id)
        comment = post.comments[0]

        change(post, comment)
        writes = _writes_of_save(monkeypatch, post_repo, post)

        assert writes == {comment.id: 1}
        reloaded = post_repo.get(post.id)
        assert [(c.id, c.content) for c in reloaded.comments] == [
            (comment.id, "changed")
        ]

    def test_each_edited_child_is_written_once(self, test_domain, monkeypatch):
        post_repo = test_domain.repository_for(Post)
        post = Post(title="Test Post", slug="test-post", content="Do Re Mi Fa")
        post.add_comments([Comment(content=name) for name in ("a", "b", "c")])
        post_repo.add(post)

        post = post_repo.get(post.id)
        by_content = {comment.content: comment for comment in post.comments}
        by_content["a"].content = "a2"
        by_content["b"].content = "b2"
        writes = _writes_of_save(monkeypatch, post_repo, post)

        assert writes == {by_content["a"].id: 1, by_content["b"].id: 1}
        reloaded = post_repo.get(post.id)
        assert {c.id: c.content for c in reloaded.comments} == {
            by_content["a"].id: "a2",
            by_content["b"].id: "b2",
            by_content["c"].id: "c",
        }

    def test_a_moved_child_added_again_is_written_once(self, test_domain, monkeypatch):
        """A child moved to another field, edited and added there again gets one write (#3062)."""
        wagon_repo = test_domain.repository_for(Wagon)
        wagon = Wagon(fitted=[Wheel(name="original")])
        wagon_repo.add(wagon)

        wagon = wagon_repo.get(wagon.id)
        wheel = wagon.fitted[0]
        wagon.remove_fitted(wheel)
        wagon.add_spare(wheel)
        wheel.name = "changed"
        wagon.add_spare(wheel)
        writes = _writes_of_save(monkeypatch, wagon_repo, wagon)

        assert writes == {wheel.id: 1}
        reloaded = wagon_repo.get(wagon.id)
        assert reloaded.fitted == []
        assert [(w.id, w.name) for w in reloaded.spare] == [(wheel.id, "changed")]

    def test_an_edited_copy_of_a_moved_child_added_later_is_written_once(
        self, test_domain, monkeypatch
    ):
        """The save stores the copy, which the field holds, and skips the first object (#3062)."""
        wagon_repo = test_domain.repository_for(Wagon)
        wagon = Wagon(fitted=[Wheel(name="original")])
        wagon_repo.add(wagon)

        wagon = wagon_repo.get(wagon.id)
        wheel = wagon.fitted[0]
        copy = wagon_repo.get(wagon.id).fitted[0]
        wagon.remove_fitted(wheel)
        wagon.add_spare(wheel)
        copy.name = "changed"
        wagon.add_spare(copy)
        writes = _writes_of_save(monkeypatch, wagon_repo, wagon)

        assert writes == {wheel.id: 1}
        reloaded = wagon_repo.get(wagon.id)
        assert reloaded.fitted == []
        assert [(w.id, w.name) for w in reloaded.spare] == [(wheel.id, "changed")]

    def test_the_last_of_two_objects_of_a_moved_child_stays_stored(
        self, test_domain, monkeypatch
    ):
        """The field holds the last object given, and the save writes that one once (#3062)."""
        wagon_repo = test_domain.repository_for(Wagon)
        wagon = Wagon(fitted=[Wheel(name="original")])
        wagon_repo.add(wagon)

        wagon = wagon_repo.get(wagon.id)
        wheel = wagon.fitted[0]
        copy = wagon_repo.get(wagon.id).fitted[0]
        wagon.remove_fitted(wheel)
        wheel.name = "first"
        copy.name = "last"
        wagon.add_spare([wheel, copy])
        assert [held is copy for held in wagon.spare] == [True]
        assert _writes_of_save(monkeypatch, wagon_repo, wagon) == {wheel.id: 1}

        reloaded = wagon_repo.get(wagon.id)
        assert reloaded.fitted == []
        assert [(w.id, w.name) for w in reloaded.spare] == [(wheel.id, "last")]

        assert _writes_of_save(monkeypatch, wagon_repo, wagon) == {}
        reloaded = wagon_repo.get(wagon.id)
        assert [(w.id, w.name) for w in reloaded.spare] == [(wheel.id, "last")]

    def test_a_new_parent_holds_the_last_of_two_objects_of_a_stored_child(
        self, test_domain
    ):
        wagon_repo = test_domain.repository_for(Wagon)
        stored = Wagon(fitted=[Wheel(name="original")])
        wagon_repo.add(stored)
        first, last = (wagon_repo.get(stored.id).fitted[0] for _ in range(2))

        wagon = Wagon(spare=[first, last])

        assert [held is last for held in wagon.spare] == [True]

    def test_two_added_children_given_one_identity_are_refused(self, test_domain):
        """The save raises, and drops neither child in silence."""
        crate_repo = test_domain.repository_for(Crate)
        crate = Crate()
        first, second = Bottle(name="first"), Bottle(name="second")
        crate.add_bottles([first, second])
        first.number = second.number = "9"

        with pytest.raises(ValidationError) as exc:
            crate_repo.add(crate)

        assert exc.value.messages == {
            "number": ["Bottle with number '9' is already present."]
        }

    def test_a_child_that_a_new_parent_saved_is_kept(self, test_domain):
        """The save of the old parent keeps the row of a removed child that another parent has stored."""
        wagon_repo = test_domain.repository_for(Wagon)
        old, new = Wagon(fitted=[Wheel(name="moved")]), Wagon()
        wagon_repo.add(old)
        wagon_repo.add(new)

        old, new = wagon_repo.get(old.id), wagon_repo.get(new.id)
        wheel = old.fitted[0]
        old.remove_fitted(wheel)
        new.steering = wheel
        wagon_repo.add(new)
        wagon_repo.add(old)

        assert wagon_repo.get(old.id).fitted == []
        assert wagon_repo.get(new.id).steering.id == wheel.id


def _hold_rows(domain, element):
    """Load each row of ``element`` into the session of the active Unit of Work.

    The session forgets a row once nothing refers to it, so keep the returned rows
    until the save.
    """
    model = domain.repository_for(element)._database_model
    session = current_uow.get_session("default")
    return session.execute(select(model)).scalars().all()


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestHasManyUniqueValue:
    @pytest.mark.parametrize("add_again", [False, True])
    def test_an_edited_child_takes_the_unique_value_of_a_removed_child(
        self, test_domain, monkeypatch, add_again
    ):
        """The save deletes the removed child before it writes the edited one (#3062)."""
        room_repo = test_domain.repository_for(Room)
        room = Room(seats=[Seat(label="a"), Seat(label="b")])
        room_repo.add(room)

        room = room_repo.get(room.id)
        seats = {seat.label: seat for seat in room.seats}
        room.remove_seats(seats["a"])
        seats["b"].label = "a"
        if add_again:
            room.add_seats(seats["b"])
        writes = _writes_of_save(monkeypatch, room_repo, room)

        assert writes == {seats["b"].id: 1}
        reloaded = room_repo.get(room.id)
        assert [(s.id, s.label) for s in reloaded.seats] == [(seats["b"].id, "a")]

    def test_the_delete_comes_first_when_the_session_holds_the_rows(self, test_domain):
        """The save deletes the removed child first when the caller's session holds each row (#3062)."""
        if getattr(provider_adapter(test_domain, "default"), "_engine", None) is None:
            pytest.skip("the provider has no SQLAlchemy session")
        room_repo = test_domain.repository_for(Room)
        room = Room(seats=[Seat(label="a"), Seat(label="b")])
        room_repo.add(room)

        with UnitOfWork():
            room = room_repo.get(room.id)
            rows = _hold_rows(test_domain, Seat)
            assert len(rows) == 2
            seats = {seat.label: seat for seat in room.seats}
            room.remove_seats(seats["a"])
            seats["b"].label = "a"
            room_repo.add(room)

        reloaded = room_repo.get(room.id)
        assert [(s.id, s.label) for s in reloaded.seats] == [(seats["b"].id, "a")]

    def test_an_edited_child_cannot_take_the_unique_value_of_a_later_child(
        self, test_domain
    ):
        """The save writes the earlier child while the later one still holds the value (#3062)."""
        if getattr(provider_adapter(test_domain, "default"), "_engine", None) is None:
            pytest.skip("the provider does not enforce the constraint on an update")
        room_repo = test_domain.repository_for(Room)
        room = Room(seats=[Seat(label="p"), Seat(label="q")])
        room_repo.add(room)

        room = room_repo.get(room.id)
        first, second = room.seats
        stored = {first.id: first.label, second.id: second.label}
        first.label = second.label
        second.label = "z"
        with pytest.raises(IntegrityError):
            room_repo.add(room)

        reloaded = room_repo.get(room.id)
        assert {s.id: s.label for s in reloaded.seats} == stored

    def test_a_database_with_no_constraint_stores_the_value_of_a_later_child(
        self, test_domain
    ):
        """An edited child takes a later child's value where no constraint checks it (#3062)."""
        if getattr(provider_adapter(test_domain, "default"), "_engine", None):
            pytest.skip("the provider enforces the constraint on an update")
        room_repo = test_domain.repository_for(Room)
        room = Room(seats=[Seat(label="p"), Seat(label="q")])
        room_repo.add(room)

        room = room_repo.get(room.id)
        first, second = room.seats
        freed = second.label
        first.label = freed
        second.label = "z"
        room_repo.add(room)

        reloaded = room_repo.get(room.id)
        assert {s.id: s.label for s in reloaded.seats} == {
            first.id: freed,
            second.id: "z",
        }

    def test_a_new_child_takes_the_unique_value_of_an_edited_child(self, test_domain):
        """The save writes the edited child before it writes the added one (#3062)."""
        room_repo = test_domain.repository_for(Room)
        room = Room(seats=[Seat(label="a")])
        room_repo.add(room)

        room = room_repo.get(room.id)
        edited, added = room.seats[0], Seat(label="a")
        edited.label = "b"
        room.add_seats(added)
        room_repo.add(room)

        reloaded = room_repo.get(room.id)
        assert {s.id: s.label for s in reloaded.seats} == {
            edited.id: "b",
            added.id: "a",
        }

    @pytest.mark.parametrize("added_again", [[], [0], [1], [0, 1], [1, 0]])
    def test_an_edited_child_takes_the_unique_value_of_an_earlier_child(
        self, test_domain, monkeypatch, added_again
    ):
        """The second child takes the value that the first one frees, whichever are added again (#3062)."""
        room_repo = test_domain.repository_for(Room)
        room = Room(seats=[Seat(label="p"), Seat(label="q")])
        room_repo.add(room)

        room = room_repo.get(room.id)
        first, second = room.seats
        freed = first.label
        first.label = "z"
        second.label = freed
        for index in added_again:
            room.add_seats([first, second][index])
        writes = _writes_of_save(monkeypatch, room_repo, room)

        assert writes == {first.id: 1, second.id: 1}
        reloaded = room_repo.get(room.id)
        assert {s.id: s.label for s in reloaded.seats} == {
            first.id: "z",
            second.id: freed,
        }

    @pytest.mark.parametrize("rows_held", [False, True])
    def test_edited_children_are_written_in_field_order(self, test_domain, rows_held):
        """The save writes edited children in the order of the field, and not of their ids (#3062)."""
        if getattr(provider_adapter(test_domain, "default"), "_engine", None) is None:
            pytest.skip("the provider has no SQLAlchemy session")
        room_repo = test_domain.repository_for(Room)
        room = Room(seats=[Seat(id="1", label="p"), Seat(id="2", label="q")])
        room_repo.add(room)

        with UnitOfWork():
            room = room_repo.get(room.id)
            rows = _hold_rows(test_domain, Seat) if rows_held else []
            assert len(rows) == (2 if rows_held else 0)
            seats = {seat.id: seat for seat in room.seats}
            room.remove_seats(seats["1"])
            room.add_seats(seats["1"])
            assert [seat.id for seat in room.seats] == ["2", "1"]
            seats["2"].label = "z"
            seats["1"].label = "q"
            room_repo.add(room)

        reloaded = room_repo.get(room.id)
        assert {s.id: s.label for s in reloaded.seats} == {"1": "q", "2": "z"}

    def test_a_value_freed_in_an_earlier_save_can_be_taken_by_an_earlier_child(
        self, test_domain
    ):
        """A save of the later child alone frees its value, inside one Unit of Work (#3062)."""
        if getattr(provider_adapter(test_domain, "default"), "_engine", None) is None:
            pytest.skip("the provider has no SQLAlchemy session")
        room_repo = test_domain.repository_for(Room)
        room = Room(seats=[Seat(id="1", label="p"), Seat(id="2", label="q")])
        room_repo.add(room)

        with UnitOfWork():
            room = room_repo.get(room.id)
            rows = _hold_rows(test_domain, Seat)
            assert len(rows) == 2
            seats = {seat.id: seat for seat in room.seats}
            room.remove_seats(seats["1"])
            room.add_seats(seats["1"])
            assert [seat.id for seat in room.seats] == ["2", "1"]
            seats["1"].label = "z"
            room_repo.add(room)
            seats["2"].label = "p"
            room_repo.add(room)

        reloaded = room_repo.get(room.id)
        assert {s.id: s.label for s in reloaded.seats} == {"1": "z", "2": "p"}

    def test_field_order_decides_when_the_session_holds_the_rows(self, test_domain):
        """The save writes the earlier child first, also when the later one has the lower id (#3062)."""
        if getattr(provider_adapter(test_domain, "default"), "_engine", None) is None:
            pytest.skip("the provider has no SQLAlchemy session")
        room_repo = test_domain.repository_for(Room)
        room = Room(seats=[Seat(id="1", label="p"), Seat(id="2", label="q")])
        room_repo.add(room)

        with pytest.raises(IntegrityError), UnitOfWork():
            room = room_repo.get(room.id)
            rows = _hold_rows(test_domain, Seat)
            assert len(rows) == 2
            seats = {seat.id: seat for seat in room.seats}
            room.remove_seats(seats["1"])
            room.add_seats(seats["1"])
            seats["2"].label = "p"
            seats["1"].label = "z"
            room_repo.add(room)

        reloaded = room_repo.get(room.id)
        assert {s.id: s.label for s in reloaded.seats} == {"1": "p", "2": "q"}


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestHasManyForeignKeyBetweenChildren:
    @staticmethod
    def _stored_hall(hall_repo):
        """Store and load a hall whose chair "b" links to its chair "a"."""
        first = Chair(name="a")
        hall = Hall(chairs=[first, Chair(name="b", next_id=first.id)])
        hall_repo.add(hall)
        hall = hall_repo.get(hall.id)
        return hall, {chair.name: chair for chair in hall.chairs}

    @staticmethod
    def _skip_without_deferred_constraints(domain):
        # SQL Server also refuses an ``ON DELETE`` action on a link from a table to
        # itself.
        engine = getattr(provider_adapter(domain, "default"), "_engine", None)
        if engine is None or engine.dialect.name not in {"postgresql", "sqlite"}:
            pytest.skip("the provider has no deferred foreign keys")

    @staticmethod
    def _links(hall_repo, hall):
        return {chair.name: chair.next_id for chair in hall_repo.get(hall.id).chairs}

    @pytest.mark.parametrize("linked_to", [None, "c"])
    def test_a_removed_child_that_a_stored_link_refers_to_is_refused(
        self, test_domain, linked_to
    ):
        """The save deletes the removed child before it changes the link of the edited one (#3062)."""
        recreate_with_foreign_key(test_domain, Chair, "next_id")
        hall_repo = test_domain.repository_for(Hall)
        hall, _ = self._stored_hall(hall_repo)
        hall.add_chairs(Chair(name="c"))
        hall_repo.add(hall)
        chairs = {chair.name: chair for chair in hall.chairs}

        chairs["b"].next_id = chairs[linked_to].id if linked_to else None
        hall.remove_chairs(chairs["a"])
        with pytest.raises(Exception, match="(?i)foreign key|reference constraint"):
            hall_repo.add(hall)

        assert self._links(hall_repo, hall) == {
            "a": None,
            "b": chairs["a"].id,
            "c": None,
        }

    @pytest.mark.parametrize("deferred", [False, True])
    def test_a_cascade_deletes_the_edited_child_before_its_write(
        self, test_domain, deferred
    ):
        """The save finds no row for the edited child, and stores nothing (#3062)."""
        self._skip_without_deferred_constraints(test_domain)
        options = {"deferrable": True, "initially": "DEFERRED"} if deferred else {}
        recreate_with_foreign_key(
            test_domain, Chair, "next_id", ondelete="CASCADE", **options
        )
        hall_repo = test_domain.repository_for(Hall)
        hall, chairs = self._stored_hall(hall_repo)

        chairs["b"].next_id = None
        hall.remove_chairs(chairs["a"])
        with pytest.raises(ObjectNotFoundError):
            hall_repo.add(hall)

        assert self._links(hall_repo, hall) == {"a": None, "b": chairs["a"].id}

    def test_a_set_null_action_accepts_both_changes_in_one_save(self, test_domain):
        self._skip_without_deferred_constraints(test_domain)
        recreate_with_foreign_key(test_domain, Chair, "next_id", ondelete="SET NULL")
        hall_repo = test_domain.repository_for(Hall)
        hall, chairs = self._stored_hall(hall_repo)

        chairs["b"].next_id = None
        hall.remove_chairs(chairs["a"])
        hall_repo.add(hall)

        assert self._links(hall_repo, hall) == {"b": None}

    def test_a_removed_child_that_another_aggregate_refers_to_fails_the_commit(
        self, test_domain
    ):
        """A save with no edited child leaves the delete to the commit (#3062)."""
        recreate_with_foreign_key(test_domain, Chair, "next_id")
        hall_repo = test_domain.repository_for(Hall)
        hall, other = Hall(chairs=[Chair(name="a")]), Hall()
        hall_repo.add(hall)
        other.add_chairs(Chair(name="b", next_id=hall.chairs[0].id))
        hall_repo.add(other)

        hall = hall_repo.get(hall.id)
        removed = hall.chairs[0]
        hall.remove_chairs(removed)
        with pytest.raises(
            TransactionError, match="(?i)foreign key|reference constraint"
        ):
            hall_repo.add(hall)

        assert self._links(hall_repo, hall) == {"a": None}
        assert self._links(hall_repo, other) == {"b": removed.id}

    def test_a_link_cleared_in_another_field_lets_the_child_go(self, test_domain):
        """The commit clears the link before the delete when the session holds the rows (#3062)."""
        recreate_with_foreign_key(test_domain, Wheel, "next_id")
        wagon_repo = test_domain.repository_for(Wagon)
        wagon = Wagon(fitted=[Wheel(name="a")])
        wagon_repo.add(wagon)
        wagon.add_spare(Wheel(name="b", next_id=wagon.fitted[0].id))
        wagon_repo.add(wagon)

        with UnitOfWork():
            wagon = wagon_repo.get(wagon.id)
            removed, linked = wagon.fitted[0], wagon.spare[0]
            rows = _hold_rows(test_domain, Wheel)
            assert len(rows) == 2
            wagon.remove_fitted(removed)
            linked.next_id = None
            wagon_repo.add(wagon)

        reloaded = wagon_repo.get(wagon.id)
        assert reloaded.fitted == []
        assert [(w.name, w.next_id) for w in reloaded.spare] == [("b", None)]

    def test_a_link_cleared_in_an_earlier_save_lets_the_child_go(self, test_domain):
        recreate_with_foreign_key(test_domain, Chair, "next_id")
        hall_repo = test_domain.repository_for(Hall)
        hall, chairs = self._stored_hall(hall_repo)

        chairs["b"].next_id = None
        hall_repo.add(hall)
        hall.remove_chairs(chairs["a"])
        hall_repo.add(hall)

        assert self._links(hall_repo, hall) == {"b": None}

    def test_a_deferred_constraint_accepts_both_changes_in_one_save(self, test_domain):
        self._skip_without_deferred_constraints(test_domain)
        recreate_with_foreign_key(
            test_domain, Chair, "next_id", deferrable=True, initially="DEFERRED"
        )
        hall_repo = test_domain.repository_for(Hall)
        hall, chairs = self._stored_hall(hall_repo)

        chairs["b"].next_id = None
        hall.remove_chairs(chairs["a"])
        hall_repo.add(hall)

        assert self._links(hall_repo, hall) == {"b": None}


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestHasManyFetchObjectsState:
    @pytest.fixture
    def team_with_members(self, test_domain):
        team = Team(name="Alpha")
        m1 = Member(name="Alice", score=10)
        m2 = Member(name="Bob", score=20)
        team.members.append(m1)
        team.members.append(m2)
        test_domain.repository_for(Team).add(team)
        return team.id

    def test_fetched_children_not_marked_changed(self, test_domain, team_with_members):
        team = test_domain.repository_for(Team).get(team_with_members)
        members = team.members
        assert len(members) == 2

        for member in members:
            assert not member.state_.is_changed, (
                f"Member {member.name} should not be marked as changed after loading"
            )

    def test_fetched_children_are_persisted(self, test_domain, team_with_members):
        team = test_domain.repository_for(Team).get(team_with_members)
        members = team.members

        for member in members:
            assert member.state_.is_persisted

    def test_fetched_children_fk_is_set(self, test_domain, team_with_members):
        team = test_domain.repository_for(Team).get(team_with_members)
        members = team.members

        for member in members:
            assert member.team_id == team_with_members

    def test_direct_child_update_not_overwritten_by_sync(
        self, test_domain, team_with_members
    ):
        member_repo = current_domain.repository_for(Member)
        team_repo = current_domain.repository_for(Team)

        team = team_repo.get(team_with_members)
        members = team.members
        target = next(m for m in members if m.name == "Alice")

        target.score = 99
        member_repo.add(target)

        refreshed_member = member_repo.query.filter(id=target.id).all().items[0]
        assert refreshed_member.score == 99

        team2 = team_repo.get(team_with_members)
        team_repo.add(team2)

        final_member = member_repo.query.filter(id=target.id).all().items[0]
        assert final_member.score == 99, (
            "Child update was overwritten by _sync_children because "
            "fetched children were erroneously marked as changed"
        )

    def test_modifying_loaded_child_marks_it_changed(
        self, test_domain, team_with_members
    ):
        team = test_domain.repository_for(Team).get(team_with_members)
        member = team.members[0]
        assert not member.state_.is_changed

        member.score = 42
        assert member.state_.is_changed

    def test_adding_new_child_after_load_does_not_affect_existing(
        self, test_domain, team_with_members
    ):
        team = test_domain.repository_for(Team).get(team_with_members)
        existing = team.members

        for member in existing:
            assert not member.state_.is_changed

        new_member = Member(name="Charlie", score=30)
        team.members.append(new_member)

        for member in existing:
            assert not member.state_.is_changed


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestPersistChildAndRemoveChild:
    def test_persist_child_saves_entity(self, test_domain):
        post = test_domain.repository_for(Post).add(
            Post(title="PC Test", slug="pc-test", content="body")
        )
        comment = Comment(content="persisted via helper")
        comment.post_id = post.id
        comment.state_.mark_new()

        repo = test_domain.repository_for(Post)
        repo._persist_child(Comment, comment)

        saved = test_domain.repository_for(Comment)._dao.get(comment.id)
        assert saved is not None
        assert saved.content == "persisted via helper"

    def test_remove_child_deletes_entity(self, test_domain):
        post = test_domain.repository_for(Post).add(
            Post(title="RC Test", slug="rc-test", content="body")
        )
        comment = Comment(content="to be removed")
        comment.post_id = post.id
        comment.state_.mark_new()

        repo = test_domain.repository_for(Post)
        repo._persist_child(Comment, comment)

        saved = test_domain.repository_for(Comment)._dao.get(comment.id)
        assert saved is not None

        repo._remove_child(Comment, comment)

        with pytest.raises(ObjectNotFoundError):
            test_domain.repository_for(Comment)._dao.get(comment.id)
