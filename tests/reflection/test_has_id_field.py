from protean import Aggregate, ApplicationService, Command, Entity
from protean.fields import field
from protean.utils.reflection import has_id_field


class Aggregate1(Aggregate):
    foo: str | None = None


class Entity1(Entity):
    foo: str | None = None


class ApplicationService1(ApplicationService):
    pass


class CommandWithId(Command):
    foo_id: str = field(identifier=True)


class CommandWithoutId(Command):
    foo_id: str | None = None


def test_elements_with_id_fields():
    assert has_id_field(Entity1) is True
    assert has_id_field(Aggregate1) is True


def test_elements_with_no_id_fields():
    assert has_id_field(ApplicationService1) is False


def test_elements_with_optional_id_field():
    assert has_id_field(CommandWithId) is True
    assert has_id_field(CommandWithoutId) is False
