import pytest

from protean import Aggregate, Entity, ValueObject
from protean.fields import HasMany, List, String, field
from protean.fields import ValueObject as ValueObjectField
from protean.port.database import DatabaseCapabilities

pytestmark = pytest.mark.requires(DatabaseCapabilities.CRUD)


class ListPalette(ValueObject):
    colors: list[str]


class ListShade(ValueObject):
    name = String(max_length=50)


class ListShadePalette(ValueObject):
    shades: list[ListShade]


class EmptyListPalette(ValueObject):
    colors: list[str] = field(default_factory=list)


class EmptyListShadePalette(ValueObject):
    shades: list[ListShade] = List(content_type=ValueObjectField(ListShade))


class ListPaletteSwatch(Aggregate):
    palette = ValueObjectField(ListPalette)


class ListShadeSwatch(Aggregate):
    palette = ValueObjectField(ListShadePalette)


class EmptyListPaletteSwatch(Aggregate):
    palette = ValueObjectField(EmptyListPalette)


class EmptyListShadeSwatch(Aggregate):
    palette = ValueObjectField(EmptyListShadePalette)


class ListPaletteCollection(Aggregate):
    swatches = HasMany("ListPaletteSwatchItem")


class ListPaletteSwatchItem(Entity, part_of=ListPaletteCollection):
    palette = ValueObjectField(ListPalette)


def _on_elasticsearch(test_domain):
    return test_domain.config["databases"]["default"]["provider"] == "elasticsearch"


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element_cls in (
        ListPalette,
        ListShade,
        ListShadePalette,
        EmptyListPalette,
        EmptyListShadePalette,
        ListPaletteSwatch,
        ListShadeSwatch,
        EmptyListPaletteSwatch,
        EmptyListShadeSwatch,
        ListPaletteCollection,
        ListPaletteSwatchItem,
    ):
        test_domain.register(element_cls)
    test_domain.init(traverse=False)


def test_list_of_strings_round_trips(test_domain):
    repository = test_domain.repository_for(ListPaletteSwatch)
    swatch = ListPaletteSwatch(palette=ListPalette(colors=["red"]))

    repository.add(swatch)
    loaded = repository.get(swatch.id)

    assert loaded.palette.colors == ["red"]


def test_empty_lists_round_trip(test_domain):
    if _on_elasticsearch(test_domain):
        pytest.skip("Elasticsearch drops value objects that contain only empty lists")

    palette_repository = test_domain.repository_for(EmptyListPaletteSwatch)
    shade_repository = test_domain.repository_for(EmptyListShadeSwatch)
    swatch = EmptyListPaletteSwatch(palette=EmptyListPalette(colors=[]))
    shade_swatch = EmptyListShadeSwatch(palette=EmptyListShadePalette(shades=[]))

    palette_repository.add(swatch)
    shade_repository.add(shade_swatch)

    assert palette_repository.get(swatch.id).palette.colors == []
    assert shade_repository.get(shade_swatch.id).palette.shades == []


def test_list_of_value_objects_round_trips(test_domain):
    if _on_elasticsearch(test_domain):
        pytest.skip("Elasticsearch does not serialize nested value-object list items")

    repository = test_domain.repository_for(ListShadeSwatch)
    palette = ListShadePalette(
        shades=[ListShade(name="amber"), ListShade(name="azure")]
    )
    swatch = ListShadeSwatch(palette=palette)

    repository.add(swatch)
    loaded = repository.get(swatch.id)

    assert loaded.palette == palette


def test_replacing_a_value_object_updates_its_list(test_domain):
    repository = test_domain.repository_for(ListPaletteSwatch)
    swatch = ListPaletteSwatch(palette=ListPalette(colors=["red"]))
    repository.add(swatch)

    loaded = repository.get(swatch.id)
    loaded.palette = ListPalette(colors=["amber", "azure"])
    repository.add(loaded)

    assert repository.get(swatch.id).palette.colors == ["amber", "azure"]


def test_unset_value_object_round_trips(test_domain):
    repository = test_domain.repository_for(ListPaletteSwatch)
    swatch = ListPaletteSwatch(palette=None)

    repository.add(swatch)
    loaded = repository.get(swatch.id)

    assert loaded.palette is None


def test_value_object_list_on_a_child_entity_round_trips(test_domain):
    repository = test_domain.repository_for(ListPaletteCollection)
    collection = ListPaletteCollection(
        swatches=[ListPaletteSwatchItem(palette=ListPalette(colors=["red", "amber"]))]
    )

    repository.add(collection)
    loaded = repository.get(collection.id)

    assert len(loaded.swatches) == 1
    assert loaded.swatches[0].palette.colors == ["red", "amber"]
