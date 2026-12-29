# A field's validators run in list order and stop at the first failure. Empty
# values skip the validators. A field annotated with a value object, or with a
# list of them, follows the same rule. A child entity field runs the whole list,
# and an empty list of child entities reaches the validators.
# ``tests/dx/test_plugin.py`` checks only that the render matches the pack. That
# test stays green when a pack edit brings back the "errors are collected"
# claim. A change that collects errors fails the behaviour tests. The skill then
# has to change too.

# No ``from __future__ import annotations``: the aggregates below name local
# validator instances in their field annotations, which must resolve when the
# class is built.
import re
from pathlib import Path
from typing import Any

import pytest

from protean import Aggregate, Entity, ValueObject, dx
from protean.dx.pack import REFERENCES_DIR as REFERENCES_DIRNAME
from protean.exceptions import ValidationError
from protean.fields import field
from tests.dx.support import load_asset

SKILL_DIR = Path(str(dx.pack_files())) / dx.SKILLS_DIR / "custom-validator"
SKILL_MD = SKILL_DIR / "SKILL.md"
COMPOSING = SKILL_DIR / REFERENCES_DIRNAME / "composing-validators.md"

COLLECTING_CLAIM = re.compile(
    r"(collect|aggregat|accumulat)\w*.{0,20}error"
    r"|error.{0,20}(collect|aggregat|accumulat)"
    r"|(all|every|each) (of the )?validators?\b.{0,15}(run|execut)"
    r"|prevent others|run independently|all validation errors at once"
    r"|reports? (all|every) errors?",
    re.IGNORECASE,
)
FIRST_FAILURE = re.compile(r"stops at the first fail", re.IGNORECASE)
NEGATED_STOP = re.compile(
    r"\b(never|not|doesn't|don't)\s+stops?\s+at the first", re.IGNORECASE
)


@pytest.mark.no_test_domain
def test_no_custom_validator_file_claims_errors_are_collected() -> None:
    files = sorted(p for p in SKILL_DIR.rglob("*") if p.suffix in {".md", ".py"})
    assert files
    for path in files:
        for line in path.read_text().splitlines():
            match = COLLECTING_CLAIM.search(line)
            assert match is None, f"{path}: {line}"


@pytest.mark.no_test_domain
@pytest.mark.parametrize("path", [SKILL_MD, COMPOSING], ids=lambda p: p.name)
def test_file_says_validation_stops_at_the_first_failure(path: Path) -> None:
    text = path.read_text()
    assert FIRST_FAILURE.search(text), path
    assert NEGATED_STOP.search(text) is None, path


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    "claim",
    [
        "all validators run, errors are collected.",
        "All validators run, and errors from each are collected.",
        "Validators run independently",
        "the user gets all validation errors at once",
        "## Error Collection",
        "Errors are aggregated per field.",
        "Every validator runs, even after a failure.",
        "All validators are run in order.",
        "The field reports all errors.",
        "A failure in one does NOT prevent others from running.",
        "Errors are accumulated across the chain.",
    ],
)
def test_collecting_claim_pattern_catches_known_wordings(claim: str) -> None:
    assert COLLECTING_CLAIM.search(claim)


@pytest.mark.no_test_domain
def test_negated_stop_pattern_catches_the_opposite_claim() -> None:
    assert NEGATED_STOP.search("Validation never stops at the first failure.")
    assert not NEGATED_STOP.search("Validation stops at the first failure.")


@pytest.mark.no_test_domain
def test_collecting_claim_pattern_passes_the_current_wording() -> None:
    text = (
        "Validators run in list order, and validation stops at the first "
        "failing validator. Later validators do not run."
    )
    assert not COLLECTING_CLAIM.search(text)


class _Rejects:
    def __init__(self, message: str) -> None:
        self.error = message
        self.calls: list[object] = []

    def __call__(self, value: object) -> None:
        self.calls.append(value)
        raise ValidationError(self.error)


class _RejectsValue:
    def __init__(self, bad: str, message: str) -> None:
        self.bad = bad
        self.error = message

    def __call__(self, value: object) -> None:
        if value == self.bad:
            raise ValidationError(self.error)


def test_only_the_first_failing_validator_reports(test_domain) -> None:
    first = _Rejects("first rule")
    second = _Rejects("second rule")

    class Account(Aggregate):
        name: str | None = field(
            max_length=100, validators=[first, second], default=None
        )

    test_domain.register(Account)

    test_domain.init(traverse=False)

    with pytest.raises(ValidationError) as exc:
        Account(name="anything")

    assert exc.value.messages["name"] == ["first rule"]
    assert first.calls == ["anything"]
    assert second.calls == []


def test_later_validator_runs_when_the_first_passes(test_domain) -> None:
    first = _RejectsValue("bad-for-first", "first rule")
    second = _RejectsValue("bad-for-second", "second rule")

    class Account(Aggregate):
        name: str | None = field(
            max_length=100, validators=[first, second], default=None
        )

    test_domain.register(Account)

    test_domain.init(traverse=False)

    with pytest.raises(ValidationError) as exc:
        Account(name="bad-for-second")

    assert exc.value.messages["name"] == ["second rule"]


@pytest.mark.parametrize("empty", ["", None])
def test_empty_value_skips_every_validator(test_domain, empty: Any) -> None:
    first = _Rejects("first rule")
    second = _Rejects("second rule")

    class Account(Aggregate):
        name: str | None = field(
            max_length=100, validators=[first, second], default=None
        )

    test_domain.register(Account)

    test_domain.init(traverse=False)

    account = Account(name=empty)
    account.name = empty

    assert account.name == empty
    assert first.calls == []
    assert second.calls == []


def test_builtin_constraint_failure_skips_custom_validators(test_domain) -> None:
    first = _Rejects("first rule")

    class Account(Aggregate):
        age: int | None = field(max_value=10, validators=[first], default=None)

    test_domain.register(Account)

    test_domain.init(traverse=False)

    with pytest.raises(ValidationError) as exc:
        Account(age=50)

    assert exc.value.messages["age"] != ["first rule"]
    assert first.calls == []


def test_value_object_field_stops_at_the_first_failure(test_domain) -> None:
    first = _Rejects("first rule")
    second = _Rejects("second rule")

    class Email(ValueObject):
        address: str | None = field(max_length=500, default=None)

    test_domain.register(Email)

    class Account(Aggregate):
        email: Email | None = field(validators=[first, second], default=None)

    test_domain.register(Account)

    test_domain.init(traverse=False)

    email = Email(address="a@example.com")
    with pytest.raises(ValidationError) as exc:
        Account(email=email)

    assert exc.value.messages["email"] == ["first rule"]
    assert first.calls == [email]
    assert second.calls == []


def test_value_object_list_field_stops_at_the_first_failure(test_domain) -> None:
    first = _Rejects("first rule")
    second = _Rejects("second rule")

    class Email(ValueObject):
        address: str = field(max_length=500)

    test_domain.register(Email)

    class Account(Aggregate):
        emails: list[Email] = field(validators=[first, second])

    test_domain.register(Account)

    test_domain.init(traverse=False)

    email = Email(address="a@example.com")
    with pytest.raises(ValidationError) as exc:
        Account(emails=[email])

    assert exc.value.messages["emails"] == ["first rule"]
    assert first.calls == [[email]]
    assert second.calls == []


def test_child_entity_field_runs_the_whole_list(test_domain) -> None:
    first = _Rejects("first rule")
    second = _Rejects("second rule")

    class Order(Aggregate):
        lines: list["Line"] = field(default_factory=list, validators=[first, second])

    class Line(Entity, part_of=Order):
        sku: str = field(max_length=20)

    test_domain.register(Order)
    test_domain.register(Line)

    test_domain.init(traverse=False)

    line = Line(sku="A1")
    with pytest.raises(ValidationError) as exc:
        Order(lines=[line])

    assert exc.value.messages["lines"] == ["first rule", "second rule"]
    assert first.calls == [[line]]
    assert second.calls == [[line]]


def test_empty_list_of_child_entities_reaches_the_validators(test_domain) -> None:
    first = _Rejects("first rule")

    class Order(Aggregate):
        lines: list["Line"] = field(default_factory=list, validators=[first])

    class Line(Entity, part_of=Order):
        sku: str = field(max_length=20)

    test_domain.register(Order)
    test_domain.register(Line)

    test_domain.init(traverse=False)

    with pytest.raises(ValidationError) as exc:
        Order()

    assert exc.value.messages["lines"] == ["first rule"]
    assert first.calls == [[]]


@pytest.mark.no_test_domain
def test_composition_asset_reports_only_the_first_failure() -> None:
    """The reference shows ``"spam__bot"`` reporting only the profanity error.

    That value also breaks the consecutive-characters rule, which comes later
    in the asset's list. Reordering the asset's validators fails this test.
    """
    asset = SKILL_DIR / "assets" / "custom_validator_composition" / "domain.py"
    if not asset.is_file():
        pytest.skip("DX pack is not unpacked on disk")
    namespace = vars(load_asset(asset))
    domain = namespace["domain"]

    with domain.domain_context():
        with pytest.raises(ValidationError) as exc:
            namespace["UserAccount"](username="spam__bot", display_name="Spam Bot")

    assert exc.value.messages["username"] == ["Value contains prohibited content"]
