import pytest

from protean import Aggregate, ValueObject
from protean.fields import List, String, field
from protean.fields import ValueObject as ValueObjectField

pytestmark = pytest.mark.postgresql


class ListPalette(ValueObject):
    colors: list[str] = field(default_factory=list)


class ListShade(ValueObject):
    name = String(max_length=50)


class ListShadePalette(ValueObject):
    shades: list[ListShade] = List(content_type=ValueObjectField(ListShade))


class ListPaletteSwatch(Aggregate):
    palette = ValueObjectField(ListPalette)


class ListShadeSwatch(Aggregate):
    palette = ValueObjectField(ListShadePalette)


@pytest.fixture
def value_object_domain(test_domain):
    for element_cls in (
        ListPalette,
        ListShade,
        ListShadePalette,
        ListPaletteSwatch,
        ListShadeSwatch,
    ):
        test_domain.register(element_cls)
    test_domain.init(traverse=False)
    test_domain.setup_database()
    try:
        yield test_domain
    finally:
        test_domain.drop_database()


def test_list_of_strings_round_trips(value_object_domain):
    repository = value_object_domain.repository_for(ListPaletteSwatch)
    swatch = ListPaletteSwatch(palette=ListPalette(colors=["red"]))

    repository.add(swatch)
    loaded = repository.get(swatch.id)

    assert loaded.palette.colors == ["red"]


def test_empty_lists_round_trip(value_object_domain):
    palette_repository = value_object_domain.repository_for(ListPaletteSwatch)
    shade_repository = value_object_domain.repository_for(ListShadeSwatch)
    swatch = ListPaletteSwatch(palette=ListPalette(colors=[]))
    shade_swatch = ListShadeSwatch(palette=ListShadePalette(shades=[]))

    palette_repository.add(swatch)
    shade_repository.add(shade_swatch)

    assert palette_repository.get(swatch.id).palette.colors == []
    assert shade_repository.get(shade_swatch.id).palette.shades == []


def test_list_of_value_objects_round_trips(value_object_domain):
    repository = value_object_domain.repository_for(ListShadeSwatch)
    palette = ListShadePalette(
        shades=[ListShade(name="amber"), ListShade(name="azure")]
    )
    swatch = ListShadeSwatch(palette=palette)

    repository.add(swatch)
    loaded = repository.get(swatch.id)

    assert loaded.palette == palette
    assert len(loaded.palette.shades) == 2
    assert all(isinstance(shade, ListShade) for shade in loaded.palette.shades)


def test_replacing_a_value_object_updates_its_list(value_object_domain):
    repository = value_object_domain.repository_for(ListPaletteSwatch)
    swatch = ListPaletteSwatch(palette=ListPalette(colors=["red"]))
    repository.add(swatch)

    loaded = repository.get(swatch.id)
    loaded.palette = ListPalette(colors=["amber", "azure"])
    repository.add(loaded)

    assert repository.get(swatch.id).palette.colors == ["amber", "azure"]
