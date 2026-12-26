"""The value-object skill and the relationships guide send a nested dict to ``from_dict``.

A field takes an object, so a file that says a field takes a dict teaches a
call that raises.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from protean import Aggregate, Domain, ValueObject, dx
from protean.dx.pack import REFERENCES_DIR as REFERENCES_DIRNAME
from protean.exceptions import ValidationError
from protean.fields import Float, String
from protean.fields import ValueObject as ValueObjectField

SKILL_DIR = Path(str(dx.pack_files())) / dx.SKILLS_DIR / "value-object"
SKILL_MD = SKILL_DIR / "SKILL.md"
NESTED = SKILL_DIR / REFERENCES_DIRNAME / "nested-value-objects.md"
RELATIONSHIPS = (
    Path(__file__).parents[2] / "docs" / "guides/domain-definition/relationships.md"
)

SKILL_CLAIM = "A plain dict in a `ValueObject` field raises `ValidationError`"
GUIDE_CLAIM = "An assigned dictionary raises `ValidationError`"
OLD_CLAIMS = (
    "also takes a plain dict",
    "or as a dict",
    "automatically convert",
)


@pytest.fixture
def nested() -> SimpleNamespace:
    domain = Domain(name="ValueObjectDicts")

    class Coordinates(ValueObject):
        latitude = Float(required=True)
        longitude = Float(required=True)

    domain.register(Coordinates)

    class Address(ValueObject):
        street = String(required=True)
        coordinates = ValueObjectField(Coordinates)

    domain.register(Address)

    class Store(Aggregate):
        name = String(required=True)
        address = ValueObjectField(Address)

    domain.register(Store)

    domain.init(traverse=False)
    return SimpleNamespace(
        domain=domain, Address=Address, Coordinates=Coordinates, Store=Store
    )


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    ("path", "claim"),
    [
        pytest.param(SKILL_MD, SKILL_CLAIM, id="SKILL.md"),
        pytest.param(NESTED, SKILL_CLAIM, id="nested-value-objects.md"),
        pytest.param(RELATIONSHIPS, GUIDE_CLAIM, id="relationships.md"),
    ],
)
def test_file_sends_a_nested_dict_to_from_dict(path: Path, claim: str) -> None:
    text = " ".join(path.read_text().split())

    assert claim in text
    assert "`from_dict`" in text
    assert [old for old in OLD_CLAIMS if old in text] == []


@pytest.mark.no_test_domain
def test_a_value_object_refuses_a_dict_for_its_nested_field(
    nested: SimpleNamespace,
) -> None:
    with pytest.raises(ValidationError) as exc:
        nested.Address(street="1 Main", coordinates={"latitude": 1.0, "longitude": 2.0})

    assert exc.value.messages == {
        "coordinates": [
            (
                "Expected a Coordinates object and got a dict. "
                "Build it with Coordinates.from_dict(...)."
            )
        ]
    }


@pytest.mark.no_test_domain
def test_from_dict_builds_value_objects_two_levels_deep(
    nested: SimpleNamespace,
) -> None:
    with nested.domain.domain_context():
        store = nested.Store.from_dict(
            {
                "name": "Corner",
                "address": {
                    "street": "1 Main",
                    "coordinates": {"latitude": 3.0, "longitude": 4.0},
                },
            }
        )

    assert store.address == nested.Address(
        street="1 Main",
        coordinates=nested.Coordinates(latitude=3.0, longitude=4.0),
    )


@pytest.mark.no_test_domain
def test_a_dict_with_a_wrong_key_raises_validation_error(
    nested: SimpleNamespace,
) -> None:
    # The wrong key ``lat`` leaves the required ``latitude`` key missing.
    with pytest.raises(ValidationError) as exc:
        nested.Address.from_dict({"street": "1 Main", "coordinates": {"lat": 1.0}})

    assert "coordinates.latitude" in exc.value.messages
    assert "latitude" not in exc.value.messages
