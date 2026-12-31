"""A domain class warns for a Pydantic field validator or setting, and raises for a ``@model_validator`` or a weaker setting."""

import gc
import json
import subprocess
import sys
import warnings
import weakref
from pathlib import Path

import pytest
from pydantic import (
    BaseModel,
    ConfigDict,
    ValidationInfo,
    field_validator,
    model_validator,
    root_validator,
    validator,
)

from protean import (
    Aggregate,
    Command,
    Domain,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
    invariant,
)
from protean._deprecation import RemovedInProtean021Warning
from protean.core.value_object import _value_object_from_entity
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import auto, field
from protean.utils.class_form import folder_candidates

pytestmark = pytest.mark.no_test_domain

KINDS = [
    Aggregate,
    Entity,
    ValueObject,
    Command,
    Event,
    Query,
    Projection,
    ProcessManager,
]
# It runs in a child interpreter, because this process has already imported many of
# the modules, and a class warns only when it is created.
IMPORT_EVERY_MODULE = Path(__file__).with_name("import_every_module.py")

# The kinds whose base sets ``validate_assignment=True``.
ASSIGNABLE_KINDS = [Aggregate, Entity, Projection, ProcessManager]
every_kind = pytest.mark.parametrize("kind", KINDS, ids=lambda kind: kind.__name__)


@pytest.fixture
def shop():
    domain = Domain(name="Shop")
    yield domain
    domain.close()


@pytest.fixture
def no_warning():
    with warnings.catch_warnings():
        warnings.simplefilter("error", RemovedInProtean021Warning)
        yield


def _only(record):
    """Return the one Protean deprecation warning in *record*."""
    found = [w for w in record if w.category is RemovedInProtean021Warning]
    assert len(found) == 1, [str(w.message) for w in found]
    return found[0]


def _lower(value):
    return value.lower() if isinstance(value, str) else value


class LowersName(BaseModel):
    @field_validator("name", mode="before", check_fields=False)
    @classmethod
    def lower_name(cls, value):
        return _lower(value)


class PlainLowersName:
    @field_validator("name", mode="before", check_fields=False)
    @classmethod
    def lower_name(cls, value):
        return _lower(value)


class ModelRule(BaseModel):
    @model_validator(mode="after")
    def check_all(self):
        return self


class PlainRule:
    @model_validator(mode="after")
    def check_all(self):
        return self


class TestFieldValidator:
    def test_the_warning_names_the_class_the_validator_and_the_replacements(self):
        with pytest.warns(RemovedInProtean021Warning) as record:

            class Account(Aggregate):
                name: str | None = None

                @field_validator("name", mode="before")
                @classmethod
                def lower_name(cls, value):
                    return _lower(value)

        warning = _only(record)
        message = str(warning.message)
        assert "`lower_name` on `Account`" in message
        assert "`field(validators=[...])`" in message
        assert "`@invariant`" in message
        assert "factory method" in message
        assert "v0.21.0" in message
        assert warning.filename == __file__

    @every_kind
    def test_every_kind_warns(self, kind):
        with pytest.warns(RemovedInProtean021Warning) as record:

            class Subject(kind):
                name: str | None = None

                @field_validator("name")
                @classmethod
                def check_name(cls, value):
                    return value

        assert "`check_name` on `Subject`" in str(_only(record).message)

    @pytest.mark.filterwarnings("ignore::pydantic.PydanticDeprecatedSince20")
    def test_a_v1_style_validator_warns(self):
        with pytest.warns(RemovedInProtean021Warning) as record:

            class Account(Aggregate):
                name: str | None = None

                @validator("name")
                def check_name(cls, value):
                    return value

        assert "`check_name` on `Account`" in str(_only(record).message)

    @pytest.mark.parametrize("mixin", [LowersName, PlainLowersName])
    def test_a_validator_from_a_mixin_warns(self, mixin):
        with pytest.warns(RemovedInProtean021Warning) as record:

            class Account(mixin, Aggregate):
                name: str | None = None

        assert "`lower_name` on `Account`" in str(_only(record).message)

    def test_a_subclass_warns_only_for_a_validator_of_its_own(self):
        with pytest.warns(RemovedInProtean021Warning):

            class Account(LowersName, Aggregate):
                name: str | None = None

        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter("always")

            class SavingsAccount(Account):
                pass

            assert record == []

            class LoanAccount(Account):
                @field_validator("name")
                @classmethod
                def check_name(cls, value):
                    return value

        message = str(_only(record).message)
        assert "`check_name` on `LoanAccount`" in message
        assert "lower_name" not in message

    def test_a_subclass_that_overrides_an_inherited_validator_warns(self):
        with pytest.warns(RemovedInProtean021Warning):

            class Account(LowersName, Aggregate):
                name: str | None = None

        with pytest.warns(RemovedInProtean021Warning) as record:

            class SavingsAccount(Account):
                @field_validator("name")
                @classmethod
                def lower_name(cls, value):
                    return value.casefold()

        assert "`lower_name` on `SavingsAccount`" in str(_only(record).message)

    @pytest.mark.parametrize("mixin", [LowersName, PlainLowersName])
    def test_a_mixin_that_overrides_an_inherited_validator_warns(self, shop, mixin):
        with pytest.warns(RemovedInProtean021Warning):

            class Account(Aggregate):
                name: str | None = None

                @field_validator("name")
                @classmethod
                def lower_name(cls, value):
                    return value

        with pytest.warns(RemovedInProtean021Warning) as record:

            class SavingsAccount(mixin, Account):
                pass

        shop.register(SavingsAccount)
        shop.init(traverse=False)
        with shop.domain_context():
            assert SavingsAccount(name="ADA").name == "ada"
        assert "`lower_name` on `SavingsAccount`" in str(_only(record).message)

    @pytest.mark.parametrize("mixin", [LowersName, PlainLowersName])
    def test_a_mixin_that_a_domain_base_already_has_does_not_warn_again(self, mixin):
        with pytest.warns(RemovedInProtean021Warning):

            class Account(mixin, Aggregate):
                name: str | None = None

        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter("always")

            class SavingsAccount(Account):
                pass

        assert record == []

    @pytest.mark.parametrize("position", [0, 1])
    def test_a_validator_of_either_domain_base_does_not_warn_again(self, position):
        with pytest.warns(RemovedInProtean021Warning):

            class Account(LowersName, Aggregate):
                name: str | None = None

        class Audited(Aggregate):
            audited_by: str | None = None

        bases = [Audited]
        bases.insert(position, Account)
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter("always")
            savings = type("SavingsAccount", tuple(bases), {"__module__": __name__})

        assert "lower_name" in savings.__pydantic_decorators__.field_validators
        assert record == []

    @pytest.mark.filterwarnings("ignore::pydantic.PydanticDeprecatedSince20")
    def test_a_root_validator_still_runs_and_gives_no_warning(self, shop):
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter("always")

            class Account(Aggregate, domain=shop):
                name: str | None = None

                @root_validator(skip_on_failure=True)
                def refuse_x(cls, values):
                    if values.get("name") == "x":
                        raise ValueError("no x")
                    return values

        assert not [w for w in record if w.category is RemovedInProtean021Warning]
        shop.init(traverse=False)
        with shop.domain_context():
            assert Account(name="y").name == "y"
            with pytest.raises(ValidationError, match="no x"):
                Account(name="x")

    def test_the_validator_still_runs(self, shop):
        with pytest.warns(RemovedInProtean021Warning):

            class Account(LowersName, Aggregate, domain=shop):
                name: str | None = None

        shop.init(traverse=False)
        with shop.domain_context():
            assert Account(name="XYZ").name == "xyz"


class TestModelConfig:
    @every_kind
    def test_a_setting_that_protean_does_not_set_warns(self, kind):
        with pytest.warns(RemovedInProtean021Warning) as record:

            class Subject(kind):
                model_config = ConfigDict(str_to_lower=True)

                name: str | None = None

        message = str(_only(record).message)
        assert "the `model_config` setting `str_to_lower` on `Subject`" in message
        assert "`field(validators=[...])`" in message

    @pytest.mark.filterwarnings("ignore::pydantic.PydanticDeprecatedSince20")
    def test_an_inner_config_class_warns(self):
        with pytest.warns(RemovedInProtean021Warning) as record:

            class Account(Aggregate):
                name: str | None = None

                class Config:
                    str_to_lower = True

        assert "`str_to_lower` on `Account`" in str(_only(record).message)

    def test_a_validator_and_a_setting_give_one_warning(self):
        with pytest.warns(RemovedInProtean021Warning) as record:

            class Account(LowersName, Aggregate):
                model_config = ConfigDict(str_strip_whitespace=True)

                name: str | None = None

        message = str(_only(record).message)
        assert "`lower_name`" in message
        assert "`str_strip_whitespace`" in message

    def test_a_subclass_that_inherits_a_setting_warns(self):
        with pytest.warns(RemovedInProtean021Warning):

            class Account(Aggregate):
                model_config = ConfigDict(str_to_lower=True)

        with pytest.warns(RemovedInProtean021Warning) as record:

            class SavingsAccount(Account):
                pass

        assert "`str_to_lower` on `SavingsAccount`" in str(_only(record).message)

    def test_the_setting_still_applies(self, shop):
        with pytest.warns(RemovedInProtean021Warning):

            class Account(Aggregate, domain=shop):
                model_config = ConfigDict(str_to_lower=True)

                name: str | None = None

        shop.init(traverse=False)
        with shop.domain_context():
            assert Account(name="XYZ").name == "xyz"

    @every_kind
    @pytest.mark.parametrize("extra", ["allow", "ignore", None])
    def test_an_extra_that_accepts_undeclared_fields_raises(
        self, no_warning, kind, extra
    ):
        with pytest.raises(IncorrectUsageError) as exc:

            class Loose(kind):
                model_config = ConfigDict(extra=extra)

                name: str | None = None

        message = str(exc.value)
        assert "`Loose`" in message
        assert f"`extra={extra!r}` where Protean sets `extra='forbid'`" in message

    @every_kind
    @pytest.mark.parametrize("value", [False, None])
    def test_validate_default_off_raises(self, no_warning, kind, value):
        with pytest.raises(IncorrectUsageError, match=f"`validate_default={value}`"):

            class Loose(kind):
                model_config = ConfigDict(validate_default=value)

    @pytest.mark.parametrize("kind", ASSIGNABLE_KINDS)
    def test_validate_assignment_off_raises(self, no_warning, kind):
        with pytest.raises(IncorrectUsageError, match="`validate_assignment=False`"):

            class Loose(kind):
                model_config = ConfigDict(validate_assignment=False)

    def test_the_message_names_every_weaker_setting(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Loose(Aggregate):
                model_config = ConfigDict(extra="allow", validate_default=False)

        assert "`extra='allow'`" in str(exc.value)
        assert "`validate_default=False`" in str(exc.value)

    def test_a_weaker_setting_from_a_mixin_raises(self):
        class Open(BaseModel):
            model_config = ConfigDict(extra="allow")

        with pytest.raises(IncorrectUsageError, match="`extra='allow'`"):

            class Loose(Aggregate, Open):
                pass

    @pytest.mark.parametrize(
        "kind", [kind for kind in KINDS if kind not in ASSIGNABLE_KINDS]
    )
    def test_validate_assignment_on_a_kind_that_sets_none_warns(self, kind):
        with pytest.warns(RemovedInProtean021Warning) as record:

            class Subject(kind):
                model_config = ConfigDict(validate_assignment=True)

        assert "`validate_assignment` on `Subject`" in str(_only(record).message)


def _before(cls, values):
    return values


def _after(self):
    return self


def _wrap(cls, values, handler, info: ValidationInfo):
    return handler(values)


MODEL_VALIDATORS = {
    "before": classmethod(_before),
    "after": _after,
    "wrap": classmethod(_wrap),
}


class TestModelValidator:
    @every_kind
    @pytest.mark.parametrize("mode", MODEL_VALIDATORS)
    def test_every_kind_refuses_every_mode(self, kind, mode):
        with pytest.raises(IncorrectUsageError) as exc:

            class Subject(kind):
                name: str | None = None

                check_all = model_validator(mode=mode)(MODEL_VALIDATORS[mode])

        message = str(exc.value)
        assert "`Subject`" in message
        assert "`check_all`" in message
        assert "`@invariant`" in message
        assert "factory method" in message

    @every_kind
    @pytest.mark.parametrize("mixin", [ModelRule, PlainRule])
    def test_every_kind_refuses_an_inherited_one(self, kind, mixin):
        with pytest.raises(IncorrectUsageError) as exc:

            class Subject(mixin, kind):
                name: str | None = None

        assert "`Subject`" in str(exc.value)
        assert "`check_all`" in str(exc.value)
        assert "`@invariant`" in str(exc.value)

    def test_a_refused_class_emits_no_deprecation_warning(self, no_warning):
        with pytest.raises(IncorrectUsageError, match="`check_all`"):

            class Account(LowersName, ModelRule, Aggregate):
                model_config = ConfigDict(str_to_lower=True)

                name: str | None = None

    def test_a_refused_class_registers_nowhere(self, shop):
        here = f"{type(self).__name__}.test_a_refused_class_registers_nowhere."

        # A nested function defines the class, because on Python 3.12 a frame can
        # keep a copy of its local variables after a `del`.
        def register_and_drop():
            class Collected(Aggregate):
                name: str | None = None

            assert Collected in folder_candidates()
            assert Collected.__qualname__.startswith(here)
            return weakref.ref(Collected)

        collected = register_and_drop()

        # The candidates are weakly held. Each bound exception's traceback keeps
        # its refused class alive for the check at the end.
        with pytest.raises(IncorrectUsageError, match="`check_all`") as _account:

            class Account(ModelRule, Aggregate, domain=shop):
                name: str | None = None

        with pytest.raises(IncorrectUsageError, match="`extra='allow'`") as _loose:

            class Loose(Aggregate):
                model_config = ConfigDict(extra="allow")

        gc.collect()
        assert collected() is None

        assert "Account" not in {
            record.name for record in shop.registry._elements["AGGREGATE"].values()
        }
        assert not [
            cls for cls in folder_candidates() if cls.__qualname__.startswith(here)
        ]


class TestDecoratorForms:
    @pytest.fixture(params=["decorator", "register"])
    def declare(self, request, shop):
        return shop.aggregate if request.param == "decorator" else shop.register

    def test_a_plain_class_warns_once(self, shop):
        with pytest.warns(RemovedInProtean021Warning) as record:

            @shop.aggregate
            class Account:
                model_config = ConfigDict(str_to_lower=True)

                name: str | None = None

                @field_validator("name")
                @classmethod
                def check_name(cls, value):
                    return value

        warning = _only(record)
        assert "`check_name`" in str(warning.message)
        assert "`str_to_lower` on `Account`" in str(warning.message)
        assert warning.filename == __file__

    def test_a_class_on_a_protean_base_warns_at_its_statement_only(self, shop, declare):
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter("always")

            class Account(LowersName, Aggregate):
                name: str | None = None

            declare(Account)

        assert "`lower_name` on `Account`" in str(_only(record).message)

    def test_a_pydantic_model_that_declares_a_validator_warns_once(self, shop):
        class Account(BaseModel):
            name: str

            @field_validator("name", mode="before")
            @classmethod
            def lower_name(cls, value):
                return _lower(value)

        with pytest.warns(RemovedInProtean021Warning) as record:
            element = shop.value_object(Account)

        assert "`lower_name` on `Account`" in str(_only(record).message)
        assert element(name="XYZ").name == "xyz"

    def test_a_pydantic_model_that_inherits_a_validator_warns_once(self, shop):
        class Account(LowersName):
            name: str

        with pytest.warns(RemovedInProtean021Warning) as record:
            element = shop.value_object(Account)

        assert "`lower_name` on `Account`" in str(_only(record).message)
        assert element(name="XYZ").name == "xyz"

    def test_a_pydantic_model_with_a_weaker_setting_from_a_base_raises(self, shop):
        class Open(BaseModel):
            model_config = ConfigDict(extra="allow")

        class Account(Open):
            name: str

        with pytest.raises(IncorrectUsageError, match="`extra='allow'`"):
            shop.value_object(Account)

    def test_a_validator_on_a_plain_base_has_no_effect(self, shop, no_warning):
        class PlainBase(PlainLowersName):
            model_config = ConfigDict(extra="allow", str_to_lower=True)

        class Account(PlainBase):
            name: str

        element = shop.value_object(Account)

        assert element(name="XYZ").name == "XYZ"
        assert element.model_config["extra"] == "forbid"

    def test_a_plain_class_with_a_model_validator_raises(self, shop):
        with pytest.raises(IncorrectUsageError, match="`Account`.*`check_all`"):

            @shop.aggregate
            class Account:
                name: str | None = None

                @model_validator(mode="after")
                def check_all(self):
                    return self

    @pytest.mark.parametrize("mixin", [ModelRule, PlainRule])
    def test_a_plain_class_that_inherits_a_model_validator_raises(self, shop, mixin):
        class Account(mixin):
            pass

        with pytest.raises(IncorrectUsageError, match="`Account`.*`check_all`"):
            shop.aggregate(Account)

    def test_a_plain_class_that_replaces_a_model_validator_is_accepted(
        self, shop, no_warning
    ):
        class Account(PlainRule):
            name: str

            def check_all(self):
                return self

        element = shop.value_object(Account)

        assert element(name="Ann").name == "Ann"

    def test_a_validator_that_replaces_one_of_the_same_name_raises(self, shop):
        class Account(PlainRule):
            @model_validator(mode="after")
            def check_all(self):
                return self

        with pytest.raises(IncorrectUsageError, match="`Account`.*`check_all`"):
            shop.aggregate(Account)

    def test_a_pydantic_model_keeps_the_validation_pydantic_compiled(self, shop):
        class Account(BaseModel):
            name: str
            opened: int = "not a number"

        account = shop.value_object(Account)(name="Ann", unknown=1)

        assert not hasattr(account, "unknown")
        assert account.opened == "not a number"

    def test_a_pydantic_model_keeps_the_settings_it_was_compiled_with(self, shop):
        class Account(BaseModel):
            model_config = ConfigDict(extra="forbid", validate_default=True)

            name: str
            opened: int = "not a number"

        element = shop.value_object(Account)

        with pytest.raises(ValidationError) as undeclared:
            element(name="Ann", opened=1, unknown=1)
        assert list(undeclared.value.messages) == ["unknown"]

        with pytest.raises(ValidationError) as bad_default:
            element(name="Ann")
        assert list(bad_default.value.messages) == ["opened"]

    def test_a_plain_class_with_a_weaker_setting_raises(self, shop):
        with pytest.raises(IncorrectUsageError, match="`extra='allow'`"):

            @shop.aggregate
            class Account:
                model_config = ConfigDict(extra="allow")

                name: str | None = None


@pytest.mark.usefixtures("no_warning")
class TestClassesThatDoNotWarn:
    @every_kind
    def test_a_setting_equal_to_proteans(self, kind):
        class Subject(kind):
            model_config = ConfigDict(extra="forbid", validate_default=True)

            name: str | None = None

        assert Subject.model_config["extra"] == "forbid"

    def test_protean_checks(self, shop):
        def refuse_x(value):
            if value == "x":
                raise ValueError("no x")

        class Account(Aggregate, domain=shop):
            name: str = field(validators=[refuse_x])

            @invariant.post
            def name_is_not_y(self):
                if self.name == "y":
                    raise ValidationError({"name": ["no y"]})

        shop.init(traverse=False)
        with shop.domain_context():
            for refused in ("x", "y"):
                with pytest.raises(ValidationError) as exc:
                    Account(name=refused)
                assert exc.value.messages == {"name": [f"no {refused}"]}


class TestClassesTheFrameworkBuilds:
    def test_they_add_no_warning(self, shop):
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter("always")

            class Account(LowersName, Aggregate, domain=shop, fact_events=True):
                model_config = ConfigDict(str_to_lower=True)

                account_id: str = auto(identifier=True)
                name: str | None = None

            shop.init(traverse=False)
            copied = _value_object_from_entity(Account)

        assert Account._fact_event_cls is not None
        assert issubclass(copied, ValueObject)
        assert "`Account`" in str(_only(record).message)

    def test_a_query_with_a_result_type_adds_no_warning(self, no_warning):
        class Summary(ValueObject):
            name: str | None = None

        with pytest.warns(RemovedInProtean021Warning):

            class Listing[ResultT](Query[ResultT]):
                model_config = ConfigDict(str_to_lower=True)

        assert Listing[Summary].model_config["str_to_lower"] is True


def test_every_class_under_src_protean_is_created_with_no_warning():
    result = subprocess.run(
        [sys.executable, str(IMPORT_EVERY_MODULE)],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )

    report = json.loads(result.stdout.splitlines()[-1])
    assert report["created"] > len(KINDS), report
    assert report["messages"] == []
    assert report["failed"] == []
