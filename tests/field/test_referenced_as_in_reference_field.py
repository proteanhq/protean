import pytest

from protean import Aggregate, Entity
from protean.exceptions import ObjectNotFoundError
from protean.fields import HasMany, field
from protean.utils.reflection import attributes


class Book(Aggregate):
    title: str | None = field(max_length=50, default=None)
    isbn: str = field(identifier=True, max_length=13)
    comments: list["Comment"] = field(via="isbn", default_factory=list)


class Comment(Entity, part_of=Book):
    content: str | None = field(max_length=50, default=None)


class Author(Aggregate):
    name: str | None = field(max_length=50, default=None)
    # The default foreign key is `author_id`.
    posts_default: list["BlogPost"] = field(default_factory=list)
    posts_custom: list["BlogPost"] = field(via="author_uuid", default_factory=list)


class BlogPost(Entity, part_of=Author):
    title: str | None = field(max_length=100, default=None)


class Course(Aggregate):
    name: str | None = field(max_length=100, default=None)
    course_id: str = field(identifier=True, max_length=10)
    instructor: "Instructor | None" = field(via="course_assigned", default=None)


class Instructor(Entity, part_of=Course):
    name: str | None = field(max_length=100, default=None)


class Project(Aggregate):
    name: str | None = field(max_length=100, default=None)
    project_code: str = field(identifier=True, max_length=10)
    lead_developer: "Developer | None" = field(via="project_ref", default=None)


class Developer(Entity, part_of=Project):
    name: str | None = field(max_length=100, default=None)
    skill_level: str | None = field(max_length=50, default=None)


def test_structure_of_entity_with_reference_field(test_domain):
    test_domain.register(Book)
    test_domain.register(Comment)
    test_domain.init(traverse=False)

    attrs = attributes(Comment)
    missing = [key for key in ["content", "isbn", "id"] if key not in attrs]
    assert not missing, f"Missing keys: {missing}"


@pytest.mark.database
class TestViaInAssociationField:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Book)
        test_domain.register(Comment)
        test_domain.register(Author)
        test_domain.register(BlogPost)
        test_domain.register(Course)
        test_domain.register(Instructor)
        test_domain.register(Project)
        test_domain.register(Developer)
        test_domain.init(traverse=False)

    def test_has_many_with_via_parameter_uses_custom_foreign_key(self, test_domain):
        book = Book(title="1984", isbn="9780451524935")
        comment = Comment(content="Great book!")
        book.comments.append(comment)

        assert hasattr(comment, "isbn")
        assert comment.isbn == book.isbn
        assert comment.isbn == "9780451524935"

    def test_has_many_with_via_parameter_persistence(self, test_domain):
        book = Book(title="Animal Farm", isbn="9780451526342")
        comment1 = Comment(content="Brilliant allegory!")
        comment2 = Comment(content="Timeless classic")

        book.comments.extend([comment1, comment2])
        test_domain.repository_for(Book).add(book)

        retrieved_book = test_domain.repository_for(Book).get(book.isbn)

        assert len(retrieved_book.comments) == 2
        assert retrieved_book.comments[0].isbn == book.isbn
        assert retrieved_book.comments[1].isbn == book.isbn

        comment_contents = [c.content for c in retrieved_book.comments]
        assert "Brilliant allegory!" in comment_contents
        assert "Timeless classic" in comment_contents

    def test_has_many_with_via_parameter_linked_attribute_method(self, test_domain):
        has_many_field = Book.__dict__["comments"]

        linked_attr = has_many_field._linked_attribute(Book)
        assert linked_attr == "isbn"

    def test_has_many_with_via_parameter_vs_default_behavior(self, test_domain):
        default_field = Author.__dict__["posts_default"]
        custom_field = Author.__dict__["posts_custom"]

        default_linked_attr = default_field._linked_attribute(Author)
        custom_linked_attr = custom_field._linked_attribute(Author)

        assert default_linked_attr == "author_id"
        assert custom_linked_attr == "author_uuid"

    def test_has_many_with_via_parameter_add_and_remove(self, test_domain):
        book = Book(title="Brave New World", isbn="9780060850524")
        comment1 = Comment(content="Dystopian masterpiece")
        comment2 = Comment(content="Thought-provoking")
        comment3 = Comment(content="Excellent world-building")

        book.comments.extend([comment1, comment2])
        assert len(book.comments) == 2
        assert comment1.isbn == book.isbn
        assert comment2.isbn == book.isbn

        book.comments.append(comment3)
        assert len(book.comments) == 3
        assert comment3.isbn == book.isbn

        book.comments.remove(comment2)
        assert len(book.comments) == 2
        remaining_comments = [c.content for c in book.comments]
        assert "Thought-provoking" not in remaining_comments
        assert "Dystopian masterpiece" in remaining_comments
        assert "Excellent world-building" in remaining_comments

    def test_has_many_with_via_parameter_filter_and_get_methods(self, test_domain):
        book = Book(title="The Great Gatsby", isbn="9780743273565")
        comment1 = Comment(content="Beautiful prose")
        comment2 = Comment(content="Tragic story")
        comment3 = Comment(content="American classic")

        book.comments.extend([comment1, comment2, comment3])

        filtered_comments = [c for c in book.comments if c.content == "Beautiful prose"]
        assert len(filtered_comments) == 1
        assert filtered_comments[0].content == "Beautiful prose"
        assert filtered_comments[0].isbn == book.isbn

        found_comment = next(
            (c for c in book.comments if c.content == "Tragic story"), None
        )
        if found_comment is None:
            raise ObjectNotFoundError("No linked entities matching criteria found")
        assert found_comment.content == "Tragic story"
        assert found_comment.isbn == book.isbn

    def test_has_many_with_via_parameter_empty_assignment(self, test_domain):
        book = Book(title="To Kill a Mockingbird", isbn="9780061120084")
        comment = Comment(content="Powerful message")

        book.comments.append(comment)
        assert len(book.comments) == 1

        book.comments = []
        assert len(book.comments) == 0

    def test_has_many_with_via_parameter_built_by_from_dict(self, test_domain):
        book = Book.from_dict(
            {
                "title": "Pride and Prejudice",
                "isbn": "9780141439518",
                "comments": [
                    {"content": "Witty dialogue"},
                    {"content": "Character development"},
                ],
            }
        )

        assert len(book.comments) == 2
        assert all(isinstance(c, Comment) for c in book.comments)
        assert book.comments[0].content == "Witty dialogue"
        assert book.comments[1].content == "Character development"
        assert book.comments[0].isbn == book.isbn
        assert book.comments[1].isbn == book.isbn

    def test_via_parameter_persistence_with_database(self, test_domain):
        book = Book(title="Database Testing", isbn="9781234567890")
        comment1 = Comment(content="Excellent database coverage")
        comment2 = Comment(content="Well structured tests")

        book.comments.extend([comment1, comment2])
        test_domain.repository_for(Book).add(book)

        book_repo = test_domain.repository_for(Book)
        retrieved_book = book_repo.get(book.isbn)

        assert len(retrieved_book.comments) == 2
        assert all(c.isbn == book.isbn for c in retrieved_book.comments)

        comment3 = Comment(content="Additional test comment")
        retrieved_book.comments.append(comment3)
        book_repo.add(retrieved_book)

        final_book = book_repo.get(book.isbn)
        assert len(final_book.comments) == 3

    def test_via_parameter_deletion_persistence(self, test_domain):
        course = Course(name="Python Programming", course_id="PY101")
        instructor = Instructor(name="Dr. Python")
        course.instructor = instructor

        test_domain.repository_for(Course).add(course)

        retrieved_course = test_domain.repository_for(Course).get(course.course_id)
        assert retrieved_course.instructor == instructor
        assert retrieved_course.instructor.course_assigned == course.course_id
        assert instructor.course.instructor.course == course

        retrieved_course.instructor = None
        test_domain.repository_for(Course).add(retrieved_course)

        final_course = test_domain.repository_for(Course).get(course.course_id)
        assert final_course.instructor is None

    def test_via_parameter_update_persistence(self, test_domain):
        project = Project(name="AI Platform", project_code="AI001")
        developer = Developer(name="Sarah Connor", skill_level="Senior")
        project.lead_developer = developer

        test_domain.repository_for(Project).add(project)

        retrieved_project = test_domain.repository_for(Project).get(
            project.project_code
        )
        retrieved_project.lead_developer.skill_level = "Principal"
        test_domain.repository_for(Project).add(retrieved_project)

        final_project = test_domain.repository_for(Project).get(project.project_code)
        assert final_project.lead_developer.skill_level == "Principal"
        assert final_project.lead_developer.project_ref == project.project_code


class University(Aggregate):
    name: str | None = field(max_length=100, default=None)
    code: str = field(identifier=True, max_length=10)
    main_campus: "Campus | None" = field(via="university_code", default=None)


class Campus(Entity, part_of=University):
    name: str | None = field(max_length=100, default=None)


def test_has_one_with_via_parameter_uses_custom_foreign_key(test_domain):
    test_domain.register(University)
    test_domain.register(Campus)
    test_domain.init(traverse=False)

    university = University(name="MIT", code="MIT001")
    campus = Campus(name="Main Campus")
    university.main_campus = campus

    assert hasattr(campus, "university_code")
    assert campus.university_code == university.code
    assert campus.university_code == "MIT001"


class Company(Aggregate):
    name: str | None = field(max_length=100, default=None)
    registration_number: str = field(identifier=True, max_length=20)
    headquarters: "HeadquartersOffice | None" = field(
        via="company_reg_num", default=None
    )


class HeadquartersOffice(Entity, part_of=Company):
    address: str | None = field(max_length=200, default=None)


def test_has_one_with_via_parameter_persistence(test_domain):
    test_domain.register(Company)
    test_domain.register(HeadquartersOffice)
    test_domain.init(traverse=False)

    company = Company(name="Tech Corp", registration_number="TC12345")
    office = HeadquartersOffice(address="123 Tech Street, Silicon Valley")
    company.headquarters = office

    test_domain.repository_for(Company).add(company)

    retrieved_company = test_domain.repository_for(Company).get(
        company.registration_number
    )

    assert retrieved_company.headquarters is not None
    assert retrieved_company.headquarters.address == "123 Tech Street, Silicon Valley"
    assert retrieved_company.headquarters.company_reg_num == company.registration_number


class School(Aggregate):
    name: str | None = field(max_length=100, default=None)
    school_id: str = field(identifier=True, max_length=10)
    principal: "Principal | None" = field(via="school_identifier", default=None)


class Principal(Entity, part_of=School):
    name: str | None = field(max_length=100, default=None)


def test_has_one_with_via_parameter_linked_attribute_method(test_domain):
    test_domain.register(School)
    test_domain.register(Principal)
    test_domain.init(traverse=False)

    school_field = School.__dict__["principal"]

    linked_attr = school_field._linked_attribute(School)
    assert linked_attr == "school_identifier"


class Department(Aggregate):
    name: str | None = field(max_length=100, default=None)
    # The default foreign key is `department_id`.
    manager_default: "Manager | None" = None
    manager_custom: "Manager | None" = field(via="dept_code", default=None)


class Manager(Entity, part_of=Department):
    name: str | None = field(max_length=100, default=None)


def test_has_one_with_via_parameter_vs_default_behavior(test_domain):
    test_domain.register(Department)
    test_domain.register(Manager)
    test_domain.init(traverse=False)

    default_field = Department.__dict__["manager_default"]
    custom_field = Department.__dict__["manager_custom"]

    default_linked_attr = default_field._linked_attribute(Department)
    custom_linked_attr = custom_field._linked_attribute(Department)

    assert default_linked_attr == "department_id"
    assert custom_linked_attr == "dept_code"


class Store(Aggregate):
    name: str | None = field(max_length=100, default=None)
    store_code: str = field(identifier=True, max_length=10)
    cashier: "Cashier | None" = field(via="assigned_store", default=None)


class Cashier(Entity, part_of=Store):
    name: str | None = field(max_length=100, default=None)


def test_has_one_with_via_parameter_assignment_and_removal(test_domain):
    test_domain.register(Store)
    test_domain.register(Cashier)
    test_domain.init(traverse=False)

    store = Store(name="Main Store", store_code="MS001")
    cashier1 = Cashier(name="John Doe")
    cashier2 = Cashier(name="Jane Smith")

    store.cashier = cashier1
    assert store.cashier == cashier1
    assert cashier1.assigned_store == store.store_code

    store.cashier = cashier2
    assert store.cashier == cashier2
    assert cashier2.assigned_store == store.store_code

    store.cashier = None
    assert store.cashier is None


class Restaurant(Aggregate):
    name: str | None = field(max_length=100, default=None)
    license_number: str = field(identifier=True, max_length=15)
    chef: "Chef | None" = field(via="restaurant_license", default=None)


class Chef(Entity, part_of=Restaurant):
    name: str | None = field(max_length=100, default=None)
    specialty: str | None = field(max_length=100, default=None)


def test_has_one_with_via_parameter_built_by_from_dict(test_domain):
    test_domain.register(Restaurant)
    test_domain.register(Chef)
    test_domain.init(traverse=False)

    restaurant = Restaurant.from_dict(
        {
            "name": "Fine Dining",
            "license_number": "FD123456",
            "chef": {"name": "Gordon Ramsay", "specialty": "Modern European"},
        }
    )

    assert isinstance(restaurant.chef, Chef)
    assert restaurant.chef.name == "Gordon Ramsay"
    assert restaurant.chef.specialty == "Modern European"
    assert restaurant.chef.restaurant_license == restaurant.license_number


class Bank(Aggregate):
    name: str | None = field(max_length=100, default=None)
    swift_code: str = field(identifier=True, max_length=15)
    branch_manager: "BranchManager | None" = field(via="bank_swift", default=None)


class BranchManager(Entity, part_of=Bank):
    name: str | None = field(max_length=100, default=None)
    experience_years: str | None = None


def test_has_one_with_via_parameter_update_scenarios(test_domain):
    test_domain.register(Bank)
    test_domain.register(BranchManager)
    test_domain.init(traverse=False)

    bank = Bank(name="Global Bank", swift_code="GLBK123")
    manager1 = BranchManager(name="Alice Johnson", experience_years="10")
    manager2 = BranchManager(name="Bob Wilson", experience_years="15")

    bank.branch_manager = manager1
    assert bank.branch_manager == manager1
    assert manager1.bank_swift == bank.swift_code

    bank.branch_manager = manager2
    assert bank.branch_manager == manager2
    assert manager2.bank_swift == bank.swift_code

    manager2.experience_years = "16"
    assert bank.branch_manager.experience_years == "16"


class Library(Aggregate):
    name: str | None = field(max_length=100, default=None)
    books = HasMany("LibraryBook", via=None)


class LibraryBook(Entity, part_of=Library):
    title: str | None = field(max_length=100, default=None)
    library_id: str | None = None


def test_via_parameter_with_none_value(test_domain):
    test_domain.register(Library)
    test_domain.register(LibraryBook)
    test_domain.init(traverse=False)

    library_field = Library.__dict__["books"]

    linked_attr = library_field._linked_attribute(Library)
    assert linked_attr == "library_id"


class Museum(Aggregate):
    name: str | None = field(max_length=100, default=None)
    exhibits = HasMany("Exhibit", via="")


class Exhibit(Entity, part_of=Museum):
    name: str | None = field(max_length=100, default=None)
    museum_id: str | None = None


def test_via_parameter_with_empty_string(test_domain):
    test_domain.register(Museum)
    test_domain.register(Exhibit)
    test_domain.init(traverse=False)

    museum_field = Museum.__dict__["exhibits"]

    linked_attr = museum_field._linked_attribute(Museum)
    assert linked_attr == "museum_id"


class Team(Aggregate):
    name: str | None = field(max_length=100, default=None)
    team_number: str = field(identifier=True, max_length=10)
    captain: "Player | None" = field(via="team_num", default=None)


class Player(Entity, part_of=Team):
    name: str | None = field(max_length=100, default=None)


def test_via_parameter_with_different_data_types(test_domain):
    test_domain.register(Team)
    test_domain.register(Player)
    test_domain.init(traverse=False)

    team = Team(name="Warriors", team_number="W001")
    player = Player(name="Michael Jordan")
    team.captain = player

    assert player.team_num == "W001"
    assert isinstance(player.team_num, str)


class Organization(Aggregate):
    name: str | None = field(max_length=100, default=None)
    org_code: str = field(identifier=True, max_length=10)
    employees: list["Person"] = field(via="employer_code", default_factory=list)
    contractors: list["Person"] = field(via="contractor_for", default_factory=list)


class Person(Entity, part_of=Organization):
    name: str | None = field(max_length=100, default=None)


def test_via_parameter_with_multiple_associations_to_same_entity(test_domain):
    test_domain.register(Organization)
    test_domain.register(Person)
    test_domain.init(traverse=False)

    org = Organization(name="Tech Company", org_code="TC001")
    employee = Person(name="John Employee")
    contractor = Person(name="Jane Contractor")

    org.employees.append(employee)
    org.contractors.append(contractor)

    assert employee.employer_code == org.org_code
    assert contractor.contractor_for == org.org_code
    assert employee.contractor_for != org.org_code  # Should be None or empty
    assert contractor.employer_code != org.org_code  # Should be None or empty


class Warehouse(Aggregate):
    name: str | None = field(max_length=100, default=None)
    warehouse_id: str = field(identifier=True, max_length=10)
    inventory_manager: "InventoryManager | None" = field(
        via="warehouse_ref", default=None
    )


class InventoryManager(Entity, part_of=Warehouse):
    name: str | None = field(max_length=100, default=None)


def test_via_parameter_preserves_type_during_assignment(test_domain):
    test_domain.register(Warehouse)
    test_domain.register(InventoryManager)
    test_domain.init(traverse=False)

    warehouse = Warehouse(name="Central Warehouse", warehouse_id="CW123")
    manager = InventoryManager(name="Alice Manager")

    warehouse.inventory_manager = manager

    assert manager.warehouse_ref == warehouse.warehouse_id
    assert type(manager.warehouse_ref) is type(warehouse.warehouse_id)
    assert isinstance(manager.warehouse_ref, str)


class Vehicle(Aggregate):
    make: str | None = field(max_length=50, default=None)
    vin: str = field(identifier=True, max_length=17)
    parts: list["VehiclePart"] = field(via="vehicle_vin", default_factory=list)


class VehiclePart(Entity, part_of=Vehicle):
    name: str | None = field(max_length=100, default=None)
    part_number: str | None = field(max_length=50, default=None)


def test_via_parameter_with_custom_identifier_field(test_domain):
    test_domain.register(Vehicle)
    test_domain.register(VehiclePart)
    test_domain.init(traverse=False)

    vehicle = Vehicle(make="Toyota", vin="1HGBH41JXMN109186")
    part1 = VehiclePart(name="Engine", part_number="ENG001")
    part2 = VehiclePart(name="Transmission", part_number="TRN001")

    vehicle.parts.extend([part1, part2])

    assert part1.vehicle_vin == vehicle.vin
    assert part2.vehicle_vin == vehicle.vin
    assert part1.vehicle_vin == "1HGBH41JXMN109186"


class Account(Aggregate):
    account_number: str | None = field(max_length=20, default=None)
    branch_code: str = field(identifier=True, max_length=10)
    transactions: list["Transaction"] = field(
        via="account_branch", default_factory=list
    )


class Transaction(Entity, part_of=Account):
    amount: str | None = field(max_length=20, default=None)
    transaction_type: str | None = field(max_length=50, default=None)


def test_via_parameter_with_composite_identifier_scenario(test_domain):
    test_domain.register(Account)
    test_domain.register(Transaction)
    test_domain.init(traverse=False)

    account = Account(account_number="123456789", branch_code="BR001")
    transaction1 = Transaction(amount="100.00", transaction_type="deposit")
    transaction2 = Transaction(amount="50.00", transaction_type="withdrawal")

    account.transactions.extend([transaction1, transaction2])

    # The link holds the identifier field branch_code and ignores account_number.
    assert transaction1.account_branch == account.branch_code
    assert transaction2.account_branch == account.branch_code
    assert transaction1.account_branch == "BR001"


class Supplier(Aggregate):
    company_name: str | None = field(max_length=100, default=None)
    supplier_code: str = field(identifier=True, max_length=15)
    products: list["Product"] = field(via="supplier_ref", default_factory=list)


class Product(Entity, part_of=Supplier):
    product_name: str | None = field(max_length=100, default=None)
    product_sku: str = field(identifier=True, max_length=20)


def test_via_parameter_with_multiple_custom_identifiers(test_domain):
    test_domain.register(Supplier)
    test_domain.register(Product)
    test_domain.init(traverse=False)

    supplier = Supplier(company_name="Tech Supplies Inc", supplier_code="TS12345")
    product1 = Product(product_name="Laptop", product_sku="LAP001")
    product2 = Product(product_name="Mouse", product_sku="MOU001")

    supplier.products.extend([product1, product2])

    assert product1.supplier_ref == supplier.supplier_code
    assert product2.supplier_ref == supplier.supplier_code

    assert product1.product_sku == "LAP001"
    assert product2.product_sku == "MOU001"


class EventVenue(Aggregate):
    venue_name: str | None = field(max_length=100, default=None)
    # The association comes before the identifier field to test initialization order.
    events: list["Event"] = field(via="venue_ref", default_factory=list)
    venue_code: str = field(identifier=True, max_length=10)


class Event(Entity, part_of=EventVenue):
    event_name: str | None = field(max_length=100, default=None)


def test_via_parameter_field_initialization_order(test_domain):
    test_domain.register(EventVenue)
    test_domain.register(Event)
    test_domain.init(traverse=False)

    venue = EventVenue(venue_name="Grand Hall", venue_code="GH001")
    event = Event(event_name="Annual Conference")

    venue.events.append(event)

    assert event.venue_ref == venue.venue_code
    assert event.venue_ref == "GH001"


class Region(Aggregate):
    name: str | None = field(max_length=100, default=None)
    region_id: int = field(identifier=True)
    offices: list["RegionalOffice"] = field(via="region_number", default_factory=list)


class RegionalOffice(Entity, part_of=Region):
    office_name: str | None = field(max_length=100, default=None)


def test_via_parameter_with_integer_identifier(test_domain):
    test_domain.register(Region)
    test_domain.register(RegionalOffice)
    test_domain.init(traverse=False)

    region = Region(name="North America", region_id=1)
    office = RegionalOffice(office_name="New York Office")

    region.offices.append(office)

    assert office.region_number == region.region_id
    assert office.region_number == 1
    assert isinstance(office.region_number, int)


class Patient(Aggregate):
    name: str | None = field(max_length=100, default=None)
    patient_uuid: str = field(identifier=True, max_length=36)
    medical_records: list["MedicalRecord"] = field(default_factory=list)


class MedicalRecord(Entity, part_of=Patient):
    diagnosis: str | None = field(max_length=200, default=None)


def test_via_parameter_with_uuid_identifier(test_domain):
    test_domain.register(Patient)
    test_domain.register(MedicalRecord)
    test_domain.init(traverse=False)

    patient = Patient(
        name="John Doe", patient_uuid="550e8400-e29b-41d4-a716-446655440000"
    )
    record = MedicalRecord(diagnosis="Annual checkup - healthy")

    patient.medical_records.append(record)

    assert record.patient_id == patient.patient_uuid
    assert record.patient_id == "550e8400-e29b-41d4-a716-446655440000"
