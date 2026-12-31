"""``_create_new()`` raises for a Pydantic validator on the identifier and for a ``model_config`` that differs from Protean's."""

from uuid import UUID

import pytest
from pydantic import ConfigDict, field_validator, validator
from pydantic.warnings import PydanticDeprecatedSince20

from protean import Aggregate, Event
from protean._deprecation import RemovedInProtean021Warning
from protean.core.aggregate import apply
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import auto, field


def refuse_leading_x(value):
    if str(value).startswith("x"):
        raise ValueError("no x")


class TicketOpened(Event, part_of="Ticket"):
    ref: str
    name: str | None = None


with pytest.warns(RemovedInProtean021Warning):

    class Ticket(Aggregate, event_sourced=True):
        ref: str = auto(identifier=True)
        name: str | None = None

        @field_validator("ref")
        @classmethod
        def refuse_x(cls, value):
            refuse_leading_x(value)
            return value

        @apply
        def opened(self, event: TicketOpened) -> None:
            self.ref = event.ref
            self.name = event.name


with pytest.warns(RemovedInProtean021Warning):

    class LowerCased(Aggregate, event_sourced=True):
        ref: str = field(identifier=True, max_length=50)

        model_config = ConfigDict(str_to_lower=True)


def register(test_domain, *classes):
    for cls in classes:
        test_domain.register(cls)
    test_domain.init(traverse=False)


@pytest.fixture
def ticket(test_domain):
    test_domain.register(TicketOpened)
    register(test_domain, Ticket)
    return Ticket


class TestValidatorOnTheIdentifier:
    # The validator accepts "abc". The class alone decides the raise.
    @pytest.mark.parametrize("ref", ["xyz", "abc"])
    def test_raises_whatever_the_value(self, ticket, ref):
        with pytest.raises(IncorrectUsageError) as exc:
            ticket._create_new(ref=ref)

        message = str(exc.value)
        assert "`Ticket._create_new()`" in message
        assert "`refuse_x` applies to `ref`" in message
        assert (
            "does not run Pydantic validators or `model_config` on the identity"
            in message
        )
        assert "`field(validators=[...])`" in message
        assert "normalize it in a factory method" in message

    def test_raises_for_a_validator_on_a_base_class(self, test_domain):
        class UrgentTicket(Ticket):
            pass

        register(test_domain, UrgentTicket)

        with pytest.raises(
            IncorrectUsageError, match=r"`UrgentTicket\._create_new\(\)`"
        ):
            UrgentTicket._create_new(ref="xyz")

    def test_raises_for_a_validator_on_every_field(self, test_domain):
        with pytest.warns(RemovedInProtean021Warning):

            class Parcel(Aggregate, event_sourced=True):
                ref: str = auto(identifier=True)

                @field_validator("*")
                @classmethod
                def check_all(cls, value):
                    return value

        register(test_domain, Parcel)

        with pytest.raises(IncorrectUsageError, match="`check_all` applies to `ref`"):
            Parcel._create_new(ref="abc")

    @pytest.mark.parametrize("target", ["id", "*"])
    def test_raises_for_an_unchecked_validator_on_the_added_id(
        self, test_domain, target
    ):
        with pytest.warns(RemovedInProtean021Warning):

            class Parcel(Aggregate, event_sourced=True):
                name: str

                @field_validator(target, check_fields=False)
                @classmethod
                def check_id(cls, value):
                    return value

        register(test_domain, Parcel)

        with pytest.raises(IncorrectUsageError, match="`check_id` applies to `id`"):
            Parcel._create_new(id="abc")

    def test_raises_for_a_pydantic_v1_style_validator(self, test_domain):
        with (
            pytest.warns(RemovedInProtean021Warning),
            pytest.warns(PydanticDeprecatedSince20, match="@validator"),
        ):

            class Parcel(Aggregate, event_sourced=True):
                ref: str = auto(identifier=True)

                @validator("ref")
                def check_ref(cls, value):
                    return value

        register(test_domain, Parcel)

        with pytest.raises(IncorrectUsageError, match="`check_ref` applies to `ref`"):
            Parcel._create_new(ref="abc")

    def test_raises_for_a_before_validator_that_names_the_identifier_second(
        self, test_domain
    ):
        with pytest.warns(RemovedInProtean021Warning):

            class Parcel(Aggregate, event_sourced=True):
                ref: str = auto(identifier=True)
                name: str | None = None

                @field_validator("name", "ref", mode="before")
                @classmethod
                def lower(cls, value):
                    return value.lower()

        register(test_domain, Parcel)

        with pytest.raises(IncorrectUsageError, match="`lower` applies to `ref`"):
            Parcel._create_new(ref="ABC")

    def test_raises_before_it_builds_the_aggregate(self, test_domain):
        calls = []

        def next_ref():
            calls.append("called")
            return "abc"

        with pytest.warns(RemovedInProtean021Warning):

            class Parcel(Aggregate, event_sourced=True):
                ref: str = field(
                    identifier=True, max_length=50, default_factory=next_ref
                )

                @field_validator("ref")
                @classmethod
                def check_ref(cls, value):
                    return value

        register(test_domain, Parcel)
        calls.clear()

        with pytest.raises(IncorrectUsageError, match="`check_ref` applies to `ref`"):
            Parcel._create_new()
        assert calls == []

    def test_names_every_cause(self, test_domain):
        with pytest.warns(RemovedInProtean021Warning):

            class Parcel(Aggregate, event_sourced=True):
                ref: str = auto(identifier=True)

                model_config = ConfigDict(str_to_lower=True)

                @field_validator("ref")
                @classmethod
                def check_ref(cls, value):
                    return value

                @field_validator("*")
                @classmethod
                def check_all(cls, value):
                    return value

        register(test_domain, Parcel)

        with pytest.raises(IncorrectUsageError) as exc:
            Parcel._create_new(ref="abc")
        message = str(exc.value)
        assert "`check_ref` applies to `ref`" in message
        assert "`check_all` applies to `ref`" in message
        assert "its `model_config` differs" in message

    def test_raises_for_a_validator_on_the_added_id(self, test_domain):
        with pytest.warns(RemovedInProtean021Warning):

            class Parcel(Aggregate, event_sourced=True):
                name: str | None = None

                @field_validator("id", check_fields=False)
                @classmethod
                def check_id(cls, value):
                    return value

        register(test_domain, Parcel)

        with pytest.raises(IncorrectUsageError, match="`check_id` applies to `id`"):
            Parcel._create_new()


class TestModelConfig:
    def test_raises_for_a_config_that_differs(self, test_domain):
        register(test_domain, LowerCased)

        with pytest.raises(
            IncorrectUsageError, match="its `model_config` differs"
        ) as exc:
            LowerCased._create_new(ref="ABC")
        assert "`LowerCased._create_new()`" in str(exc.value)

    @pytest.mark.parametrize(
        "config", [ConfigDict(strict=True), ConfigDict(title="Parcel")]
    )
    def test_raises_for_any_setting_that_differs(self, test_domain, config):
        with pytest.warns(RemovedInProtean021Warning):

            class Parcel(Aggregate, event_sourced=True):
                ref: str = auto(identifier=True)

                model_config = config

        register(test_domain, Parcel)

        with pytest.raises(IncorrectUsageError, match="its `model_config` differs"):
            Parcel._create_new(ref="abc")

    def test_raises_for_an_inherited_config(self, test_domain):
        with pytest.warns(RemovedInProtean021Warning):

            class Label(LowerCased):
                pass

        register(test_domain, Label)

        with pytest.raises(
            IncorrectUsageError, match="its `model_config` differs"
        ) as exc:
            Label._create_new(ref="ABC")
        assert "`Label._create_new()`" in str(exc.value)


class TestClassesThatStillCreate:
    def test_a_validator_on_another_field_and_an_equal_config(self, test_domain):
        with pytest.warns(RemovedInProtean021Warning):

            class Parcel(Aggregate, event_sourced=True):
                ref: str = auto(identifier=True)
                name: str | None = None

                # Protean sets the same value.
                model_config = ConfigDict(extra="forbid")

                @field_validator("name")
                @classmethod
                def check_name(cls, value):
                    return value

        register(test_domain, Parcel)

        assert Parcel._create_new(ref="xyz").ref == "xyz"

    def test_an_override_that_moves_the_validator_to_another_field(self, test_domain):
        with pytest.warns(RemovedInProtean021Warning):

            class NamedTicket(Ticket):
                @field_validator("name")
                @classmethod
                def refuse_x(cls, value):
                    refuse_leading_x(value)
                    return value

        register(test_domain, NamedTicket)

        assert NamedTicket._create_new(ref="xyz").ref == "xyz"

    def test_field_validators_run_on_the_identity(self, test_domain):
        class Parcel(Aggregate, event_sourced=True):
            ref: str = field(
                identifier=True, max_length=50, validators=[refuse_leading_x]
            )

        register(test_domain, Parcel)

        with pytest.raises(ValidationError) as exc:
            Parcel._create_new(ref="xyz")
        assert exc.value.messages == {"ref": ["no x"]}
        assert Parcel._create_new(ref="abc").ref == "abc"

    def test_auto_validators_run_on_a_generated_identity(self, test_domain):
        class Parcel(Aggregate, event_sourced=True):
            ref: str = auto(identifier=True, validators=[refuse_leading_x])

        register(test_domain, Parcel)

        generated = Parcel._create_new().ref
        assert str(UUID(generated)) == generated
        with pytest.raises(ValidationError) as exc:
            Parcel._create_new(ref="xyz")
        assert exc.value.messages == {"ref": ["no x"]}


class TestOtherPathsWithAHook:
    def test_the_constructor_runs_the_validator(self, ticket):
        with pytest.raises(ValidationError) as exc:
            ticket(ref="xyz", name="n")
        assert exc.value.messages == {"ref": ["no x"]}

    def test_from_events_rebuilds_the_aggregate(self, ticket):
        rebuilt = ticket.from_events([TicketOpened(ref="abc", name="n")])

        assert rebuilt.ref == "abc"
        assert rebuilt.name == "n"

    def test_from_events_runs_the_validator_when_a_handler_sets_the_field(self, ticket):
        with pytest.raises(ValidationError) as exc:
            ticket.from_events([TicketOpened(ref="xyz", name="n")])
        assert exc.value.messages == {"ref": ["no x"]}

    def test_the_constructor_applies_the_config(self, test_domain):
        register(test_domain, LowerCased)

        assert LowerCased(ref="ABC").ref == "abc"

    def test_from_events_rebuilds_an_aggregate_with_a_config(self, test_domain):
        class LabelPrinted(Event, part_of="Label"):
            ref: str = field(max_length=50)

        with pytest.warns(RemovedInProtean021Warning):

            class Label(LowerCased):
                @apply
                def printed(self, event: LabelPrinted) -> None:
                    self.ref = event.ref

        test_domain.register(LabelPrinted)
        register(test_domain, Label)

        # The config applies when the handler sets the field.
        assert Label.from_events([LabelPrinted(ref="ABC")]).ref == "abc"


def test_an_unregistered_class_gets_the_registration_error(test_domain):
    with pytest.raises(IncorrectUsageError) as exc:
        LowerCased._create_new(ref="ABC")
    assert "model_config" not in str(exc.value)
