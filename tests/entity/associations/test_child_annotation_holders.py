"""Which fields hold a child of an annotation-built field, and how a load reads them back."""

from typing import ForwardRef, Optional, Union

import pytest

from protean import Aggregate, Entity, Event, apply
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Auto, HasMany, Reference, auto, field
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from protean.utils.inflection import underscore
from protean.utils.query import Q
from protean.utils.reflection import fields


@pytest.fixture
def person_cls(test_domain):
    class Person(Aggregate):
        employees: list["Worker"] = field(default_factory=list, via="employer_id")
        lead: "Worker | None" = field(default=None, via="lead_id")
        backup: "Worker | None" = field(default=None, via="backup_id")

    test_domain.register(Person)

    class Worker(Entity, part_of=Person):
        name: str

    test_domain.register(Worker)

    test_domain.init(traverse=False)
    return Person


def worker_of(person_cls):
    return fields(person_cls)["lead"].to_cls


def names(person):
    return (
        [worker.name for worker in person.employees],
        person.lead and person.lead.name,
        person.backup and person.backup.name,
    )


class TestMovesBetweenFields:
    def test_a_single_child_moved_into_a_list_loads_once(self, test_domain, person_cls):
        repo = test_domain.repository_for(person_cls)
        person = person_cls(lead=worker_of(person_cls)(name="Ann"))
        repo.add(person)
        loaded = repo.get(person.id)

        worker = loaded.lead
        loaded.lead = None
        loaded.employees.append(worker)
        repo.add(loaded)

        assert names(repo.get(loaded.id)) == (["Ann"], None, None)

    def test_a_listed_child_moved_into_a_single_field_loads_once(
        self, test_domain, person_cls
    ):
        repo = test_domain.repository_for(person_cls)
        person = person_cls(employees=[worker_of(person_cls)(name="Bo")])
        repo.add(person)
        loaded = repo.get(person.id)

        worker = loaded.employees[0]
        loaded.employees.remove(worker)
        loaded.lead = worker
        repo.add(loaded)

        assert names(repo.get(person.id)) == ([], "Bo", None)

    def test_a_single_child_moved_into_another_single_field_loads_once(
        self, test_domain, person_cls
    ):
        repo = test_domain.repository_for(person_cls)
        person = person_cls(lead=worker_of(person_cls)(name="Cy"))
        repo.add(person)
        loaded = repo.get(person.id)

        worker = loaded.lead
        loaded.lead = None
        loaded.backup = worker
        repo.add(loaded)

        assert names(repo.get(person.id)) == ([], None, "Cy")

    def test_a_replaced_single_child_drops_its_link(self, person_cls):
        worker = worker_of(person_cls)(name="Di")
        person = person_cls(lead=worker)

        person.lead = None

        assert worker.lead_id is None

    def test_a_child_moved_from_a_descriptor_field_loads_once(self, test_domain):
        class Team(Aggregate):
            members = HasMany("Player")
            captain: "Player | None" = field(default=None, via="captain_of")

        test_domain.register(Team)

        class Player(Entity, part_of=Team):
            name: str

        test_domain.register(Player)

        test_domain.init(traverse=False)
        repo = test_domain.repository_for(Team)
        team = Team(members=[Player(name="Ed")])
        repo.add(team)
        loaded = repo.get(team.id)

        player = loaded.members[0]
        loaded.members.remove(player)
        loaded.captain = player
        repo.add(loaded)

        reloaded = repo.get(team.id)
        assert [p.name for p in reloaded.members] == []
        assert reloaded.captain.name == "Ed"

    def test_a_moved_child_keeps_its_own_children(self, test_domain):
        class Crew(Aggregate):
            members: list["Diver"] = field(default_factory=list)
            leader: "Diver | None" = field(default=None, via="leader_of")

        test_domain.register(Crew)

        class Diver(Entity, part_of=Crew):
            name: str
            tanks: list["Tank"]

        test_domain.register(Diver)

        class Tank(Entity, part_of=Diver):
            code: str

        test_domain.register(Tank)

        test_domain.init(traverse=False)
        repo = test_domain.repository_for(Crew)
        crew = Crew(members=[Diver(name="Ed", tanks=[Tank(code="T1")])])
        repo.add(crew)
        loaded = repo.get(crew.id)

        diver = loaded.members[0]
        loaded.members.remove(diver)
        loaded.leader = diver
        repo.add(loaded)

        reloaded = repo.get(crew.id)
        assert reloaded.members == []
        assert [tank.code for tank in reloaded.leader.tanks] == ["T1"]

    def test_removing_a_child_with_a_required_list_saves(self, test_domain):
        class Crew(Aggregate):
            members: list["Diver"] = field(default_factory=list)

        test_domain.register(Crew)

        class Diver(Entity, part_of=Crew):
            name: str
            tanks: list["Tank"]

        test_domain.register(Diver)

        class Tank(Entity, part_of=Diver):
            code: str

        test_domain.register(Tank)

        test_domain.init(traverse=False)
        repo = test_domain.repository_for(Crew)
        crew = Crew(members=[Diver(name="Ed", tanks=[Tank(code="T1")])])
        repo.add(crew)
        loaded = repo.get(crew.id)

        loaded.members.remove(loaded.members[0])
        repo.add(loaded)

        assert repo.get(crew.id).members == []
        assert test_domain.repository_for(Tank)._dao.query.all().total == 0


class TestOneFieldOnce:
    def test_a_list_that_holds_one_child_twice_raises(self, person_cls):
        worker = worker_of(person_cls)(name="Fay")

        with pytest.raises(ValidationError) as exc:
            person_cls(employees=[worker, worker])

        assert exc.value.messages["employees"] == [
            (
                f"holds the `Worker` `{worker.id}` twice. A child sits in one field "
                f"of its parent, once"
            )
        ]

    def test_an_unsaved_child_with_an_unset_identifier_held_twice_raises(
        self, test_domain
    ):
        class Ledger(Aggregate):
            lines: list["Line"] = field(default_factory=list)
            first: "Line | None" = field(default=None, via="first_id")

        test_domain.register(Ledger)

        class Line(Entity, part_of=Ledger):
            number = Auto(identifier=True, default=None)
            memo: str

        test_domain.register(Line)

        test_domain.init(traverse=False)
        line = Line(memo="Rent")

        with pytest.raises(ValidationError) as twice:
            Ledger(lines=[line, line])
        with pytest.raises(ValidationError) as two_fields:
            Ledger(lines=[line], first=line)

        assert twice.value.messages["lines"][0].startswith(
            "holds the `Line` unsaved child twice."
        )
        assert list(two_fields.value.messages) == ["first"]
        assert len(Ledger(lines=[Line(memo="A"), Line(memo="B")]).lines) == 2

    def test_a_child_in_a_descriptor_field_and_an_annotated_field_raises(
        self, test_domain
    ):
        class Firm(Aggregate):
            employees = HasMany("Clerk")
            contractors: list["Clerk"] = field(default_factory=list, via="client_id")

        test_domain.register(Firm)

        class Clerk(Entity, part_of=Firm):
            name: str

        test_domain.register(Clerk)

        test_domain.init(traverse=False)
        clerk = Clerk(name="Al")

        with pytest.raises(ValidationError) as exc:
            Firm(employees=[clerk], contractors=[clerk])

        assert list(exc.value.messages) == ["contractors"]

    def test_a_child_in_two_descriptor_fields_raises_nothing(self, test_domain):
        class Firm(Aggregate):
            employees = HasMany("Clerk")
            contractors: list["Clerk"] = field(default_factory=list, via="client_id")
            temps = HasMany("Clerk")

        test_domain.register(Firm)

        class Clerk(Entity, part_of=Firm):
            name: str

        test_domain.register(Clerk)

        test_domain.init(traverse=False)
        clerk = Clerk(name="Al")

        firm = Firm(employees=[clerk], temps=[clerk])

        assert firm.temps == [clerk]

    def test_a_child_in_two_fields_raises(self, person_cls):
        worker = worker_of(person_cls)(name="Gus")

        with pytest.raises(ValidationError) as exc:
            person_cls(lead=worker, backup=worker)

        assert "backup" in exc.value.messages
        assert exc.value.messages["backup"][0].startswith(
            f"holds the `Worker` `{worker.id}` as `lead` does."
        )

    def test_a_refused_add_keeps_the_list_and_the_child(self, person_cls):
        worker = worker_of(person_cls)(name="Hal")
        person = person_cls(lead=worker)

        with pytest.raises(ValidationError):
            person.employees.append(worker)

        assert person.employees == []
        assert worker.employer_id is None
        assert person.lead is worker


class TestQuotedOptionalChild:
    @pytest.mark.parametrize(
        "annotation",
        [
            Optional[ForwardRef("Parcel")],  # noqa: UP045 - Optional is the case under test
            Union[ForwardRef("Parcel"), None],  # noqa: UP007 - Union is the case under test
        ],
        ids=["optional", "union"],
    )
    def test_frozen_validators_and_via_hold(self, test_domain, annotation):
        def no_courier_x(parcel):
            if parcel.carrier == "X":
                raise ValueError("Courier X is not used")

        namespace = {
            "__annotations__": {"parcel": annotation},
            "parcel": field(
                default=None, frozen=True, validators=[no_courier_x], via="sent_by"
            ),
            "__module__": __name__,
        }
        sender_cls = type("Sender", (Aggregate,), namespace)
        test_domain.register(sender_cls)

        class Parcel(Entity, part_of=sender_cls):
            carrier: str

        test_domain.register(Parcel)

        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as refused:
            sender_cls(parcel=Parcel(carrier="X"))
        sender = sender_cls(parcel=Parcel(carrier="A"))
        with pytest.raises(ValidationError) as frozen:
            sender.parcel = Parcel(carrier="B")

        assert refused.value.messages["parcel"] == ["Courier X is not used"]
        assert "parcel" in frozen.value.messages
        assert sender.parcel.carrier == "A"
        assert sender.parcel.sent_by == sender.id


class TestViaNames:
    @pytest.mark.parametrize("via", ["id", "sku", "state_", "meta_"])
    def test_via_naming_an_attribute_of_the_child_raises(self, test_domain, via):
        class Basket(Aggregate):
            lines: list["Line"] = field(default_factory=list, via=via)

        test_domain.register(Basket)

        class Line(Entity, part_of=Basket):
            sku: str
            notes: list["Note"] = field(default_factory=list)

        test_domain.register(Line)

        class Note(Entity, part_of=Basket):
            text: str

        test_domain.register(Note)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert str(exc.value) == (
            f"Field `lines` of `Basket` names its link `{via}` with `via`, and "
            f"`Line.{via}` already exists. Name another link with `via`."
        )

    @pytest.mark.parametrize("prefix", ["add", "remove", "get_one_from", "filter"])
    def test_a_name_of_a_removed_child_method_can_be_the_link(
        self, test_domain, prefix
    ):
        via = f"{prefix}_notes"

        class Basket(Aggregate):
            lines: list["Line"] = field(default_factory=list, via=via)

        class Line(Entity, part_of=Basket):
            sku: str
            notes: list["Note"] = field(default_factory=list)

        class Note(Entity, part_of=Line):
            text: str

        for element in (Basket, Line, Note):
            test_domain.register(element)
        test_domain.init(traverse=False)

        basket = Basket(lines=[Line(sku="pen", notes=[Note(text="blue")])])

        assert getattr(basket.lines[0], via) == basket.id

    @pytest.mark.parametrize(
        "parent", ["AddNotes", "RemoveNotes", "GetOneFromNotes", "FilterNotes"]
    )
    def test_a_name_of_a_removed_child_method_can_be_the_parent(
        self, test_domain, parent
    ):
        namespace = {
            "__annotations__": {"lines": list[ForwardRef("Line")]},
            "lines": field(default_factory=list),
            "__module__": __name__,
        }
        parent_cls = type(parent, (Aggregate,), namespace)

        class Line(Entity, part_of=parent_cls):
            sku: str
            notes: list["Note"] = field(default_factory=list)

        class Note(Entity, part_of=Line):
            text: str

        for element in (parent_cls, Line, Note):
            test_domain.register(element)
        test_domain.init(traverse=False)

        holder = parent_cls(lines=[Line(sku="pen", notes=[Note(text="blue")])])

        assert getattr(holder.lines[0], underscore(parent)) is holder

    def test_via_naming_a_stored_link_of_the_child_raises(self, test_domain):
        class Warehouse(Aggregate):
            name: str

        test_domain.register(Warehouse)

        class Basket(Aggregate):
            lines: list["Line"] = field(default_factory=list, via="warehouse_id")

        test_domain.register(Basket)

        class Line(Entity, part_of=Basket):
            warehouse = Reference(Warehouse)

        test_domain.register(Line)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`Line.warehouse_id` already exists" in str(exc.value)

    def test_via_with_a_double_underscore_raises(self, test_domain):
        class Basket(Aggregate):
            lines: list["Line"] = field(default_factory=list, via="basket__ref")

        test_domain.register(Basket)

        class Line(Entity, part_of=Basket):
            sku: str

        test_domain.register(Line)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert str(exc.value) == (
            "Field `lines` of `Basket` declares `via` as `'basket__ref'`. `via` "
            "takes a name for a new attribute of `Line`, with no `__` in it."
        )


class TestClassCreationRefusals:
    def test_an_abstract_child_raises(self, test_domain):
        class BaseItem(Entity, abstract=True):
            sku: str

        with pytest.raises(IncorrectUsageError) as exc:

            class Cart(Aggregate):
                items: list[BaseItem] = field(default_factory=list)

        assert str(exc.value) == (
            "Field `items` of `Cart` names the abstract entity `BaseItem`. A "
            "child field holds a concrete entity."
        )

    def test_a_bare_shared_type_that_names_a_child_raises(self):
        class Item(Entity, part_of="Cart"):
            sku: str

        type Items = list[Item]

        with pytest.raises(IncorrectUsageError) as exc:
            type(
                "Cart",
                (Aggregate,),
                {"__annotations__": {"items": Items}, "__module__": __name__},
            )

        assert "Field `items` of `Cart` is annotated with" in str(exc.value)
        assert "written out in the field's own annotation" in str(exc.value)

    def test_a_reference_named_as_the_parent_names_the_declared_field(self):
        class Line(Entity, part_of="Basket"):
            basket = Reference("Basket")

        with pytest.raises(IncorrectUsageError) as exc:

            class Basket(Aggregate):
                lines: list[Line] = field(default_factory=list)

        assert str(exc.value) == (
            "Field `lines` of `Basket` links each `Line` to its basket through "
            "`Line.basket_id`, and `Line.basket` declares a `Reference` to "
            "`Basket` itself. Remove `Line.basket`. The link to the parent "
            "comes from the parent's field, and `via` names it."
        )


def test_an_entity_in_two_lists_saves_and_loads(test_domain):
    class Post(Aggregate):
        notes: list["Note"] = field(default_factory=list)
        comments: list["Comment"] = field(default_factory=list)

    test_domain.register(Post)

    class Comment(Entity, part_of=Post):
        text: str
        notes: list["Note"] = field(default_factory=list)

    test_domain.register(Comment)

    class Note(Entity, part_of=Post):
        body: str

    test_domain.register(Note)

    test_domain.init(traverse=False)
    repo = test_domain.repository_for(Post)
    post = Post(
        notes=[Note(body="a")],
        comments=[Comment(text="c", notes=[Note(body="b")])],
    )
    repo.add(post)

    loaded = repo.get(post.id)

    assert [note.body for note in loaded.notes] == ["a"]
    assert [note.body for note in loaded.comments[0].notes] == ["b"]


class TestCountsOnLoad:
    def test_a_repository_load_checks_the_count(self, test_domain):
        class Order(Aggregate):
            items: list["Item"] = field(default_factory=list, max_length=1)

        test_domain.register(Order)

        class Item(Entity, part_of=Order):
            sku: str

        test_domain.register(Item)

        test_domain.init(traverse=False)
        order = Order(items=[Item(sku="A-1")])
        # The stored rows break the count, as after a lower ``max_length``.
        order._disable_invariant_checks = True
        order.items.append(Item(sku="A-2"))
        repo = test_domain.repository_for(Order)
        repo.add(order)

        with pytest.raises(ValidationError) as exc:
            repo.get(order.id)

        assert exc.value.messages["items"] == ["should have at most 1 item"]

    def test_a_rebuild_from_events_checks_the_count(self, test_domain):
        class Opened(Event, part_of="Tab"):
            tab_id: str

        class Ordered(Event, part_of="Tab"):
            tab_id: str
            dish: str

        class Dish(Entity, part_of="Tab"):
            name: str

        class Tab(Aggregate, event_sourced=True):
            tab_id: str = auto(identifier=True)
            dishes: list[Dish] = field(default_factory=list, max_length=1)

            @apply
            def opened(self, event: Opened):
                self.tab_id = event.tab_id

            @apply
            def ordered(self, event: Ordered):
                self.dishes.append(Dish(name=event.dish))

        for element in (Tab, Dish, Opened, Ordered):
            test_domain.register(element)
        test_domain.init(traverse=False)

        events = [
            Opened(tab_id="t-1"),
            Ordered(tab_id="t-1", dish="Soup"),
            Ordered(tab_id="t-1", dish="Bread"),
        ]

        assert [dish.name for dish in Tab.from_events(events[:2]).dishes] == ["Soup"]
        with pytest.raises(ValidationError) as exc:
            Tab.from_events(events)
        assert exc.value.messages == {"dishes": ["should have at most 1 item"]}


def test_a_required_single_child_records_no_min_length(test_domain):
    class Cart(Aggregate):
        parcel: "Parcel"

    test_domain.register(Cart)

    class Parcel(Entity, part_of=Cart):
        code: str

    test_domain.register(Parcel)

    test_domain.init(traverse=False)
    ir = IRBuilder(test_domain).build()

    entry = ir["clusters"][fqn(Cart)]["aggregate"]["fields"]["parcel"]
    assert entry == {"kind": "has_one", "target": fqn(Parcel)}


class TestDescriptorParentLink:
    def test_a_reference_named_as_the_parent_with_another_link_raises(
        self, test_domain
    ):
        class Post(Aggregate):
            comments = HasMany("Comment")

        test_domain.register(Post)

        class Comment(Entity, part_of=Post):
            post = Reference(Post, referenced_as="article_id")

        test_domain.register(Comment)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert str(exc.value) == (
            "Field `comments` of `Post` cannot link to `Comment.post`, a "
            "`Reference` that holds the link `article_id`. `Comment` links to "
            "`Post` through a `Reference` named `post` that holds the link "
            "`post_id`. Rename `Comment.post` to `post`, and give it the link "
            "`post_id`."
        )

    def test_an_annotation_before_a_descriptor_on_one_link_raises(self, test_domain):
        class Worker(Entity, part_of="Person"):
            name: str

        test_domain.register(Worker)

        class Person(Aggregate):
            contractors: list[Worker] = field(default_factory=list)
            employees = HasMany(Worker)

        test_domain.register(Person)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Person.contractors" in str(exc.value)
        assert "Person.employees" in str(exc.value)

    def test_an_annotation_on_a_descriptors_custom_link_raises(self, test_domain):
        class Team(Aggregate):
            members = HasMany("Player", via="team_ref")
            leads: list["Player"] = field(default_factory=list, via="team_ref")

        test_domain.register(Team)

        class Player(Entity, part_of=Team):
            name: str

        test_domain.register(Player)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Team.members" in str(exc.value)
        assert "Team.leads" in str(exc.value)


class TestExtraLinks:
    def test_a_child_held_only_through_an_extra_link_reaches_its_parent(
        self, person_cls
    ):
        worker = worker_of(person_cls)(name="Ida")
        person = person_cls(lead=worker)

        assert worker.employer_id is None
        assert worker.lead_id == person.id
        assert worker.person is person

    def test_a_child_loaded_through_an_extra_link_reaches_its_parent(
        self, test_domain, person_cls
    ):
        repo = test_domain.repository_for(person_cls)
        person = person_cls(backup=worker_of(person_cls)(name="Jo"))
        repo.add(person)

        loaded = repo.get(person.id)

        assert loaded.backup.backup_id == person.id
        assert loaded.backup.person is loaded

    def test_clearing_an_extra_link_drops_the_parent(self, person_cls):
        worker = worker_of(person_cls)(name="Ida")
        person_cls(backup=worker)

        worker.backup_id = None

        assert worker.person is None

    def test_deleting_an_extra_link_drops_the_parent(self, person_cls):
        worker = worker_of(person_cls)(name="Ida")
        person_cls(backup=worker)

        del worker.backup_id

        assert worker.person is None

    def test_a_claim_that_changes_an_extra_link_reads_the_new_parent(self, test_domain):
        parents = []
        stored = []

        class Person(Aggregate):
            lead: "Worker | None" = field(default=None, via="lead_id")
            backup: "Worker | None" = field(default=None, via="backup_id")

        test_domain.register(Person)

        class Worker(Entity, part_of=Person):
            name: str

            def model_post_init(self, context, /):
                super().model_post_init(context)
                # The parent is stored after its child is built.
                if stored:
                    parents.append(self.person.id)

        test_domain.register(Worker)

        test_domain.init(traverse=False)
        repo = test_domain.repository_for(Person)
        other = Person()
        repo.add(other)
        person = Person(backup=Worker(name="Ida"))
        repo.add(person)
        stored.append(person)

        (claimed,) = test_domain.repository_for(Worker)._dao.claim(
            Q(name="Ida"), {"backup_id": other.id}, limit=1
        )

        # The load cached the old parent before the claim changed the link.
        assert parents[0] == person.id
        assert claimed.person.id == other.id

    def test_changing_an_extra_link_reads_the_new_parent(self, test_domain, person_cls):
        repo = test_domain.repository_for(person_cls)
        other = person_cls()
        repo.add(other)
        worker = worker_of(person_cls)(name="Ida")
        person_cls(backup=worker)

        worker.backup_id = other.id

        assert worker.person.id == other.id
