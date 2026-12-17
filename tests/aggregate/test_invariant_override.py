"""A subclass replaces an inherited aggregate invariant only with an ``@invariant`` method.

A plain method that shadows an inherited invariant raises at registration.
"""

import pytest

from protean import Aggregate
from protean.core.entity import invariant
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Integer


class Base(Aggregate):
    n: Integer()

    @invariant.post
    def n_rule(self):
        if self.n is not None and self.n > 5:
            raise ValidationError({"n": ["base: n must be at most 5"]})


class PostOverride(Base):
    @invariant.post
    def n_rule(self):
        if self.n is not None and self.n > 10:
            raise ValidationError({"n": ["child: n must be at most 10"]})


class PreOverride(Base):
    @invariant.pre
    def n_rule(self):
        pass


class NoOverride(Base):
    pass


class PlainMethodShadow:
    class Child(Base):
        def n_rule(self):
            pass


class Leaf(PostOverride):
    def n_rule(self):
        pass


class ChildWithNewMethodName(Base):
    def describe(self):
        return "child"


class ChildWithNewInvariant(Base):
    @invariant.post
    def other_rule(self):
        pass


class ChildWithFieldNamedLikeInvariant(Base):
    n_rule = 3


class PlainClassmethodShadow:
    class Child(Base):
        @classmethod
        def n_rule(cls):
            pass


class Describing:
    def n_rule(self):
        pass


class ChildWithPlainMixin(Describing, Base):
    pass


class Exporting:
    @invariant.post
    def to_dict(self):
        pass


class ChildWithExportingMixin(Aggregate, Exporting):
    n: Integer()


def check(*args):
    pass


class InvariantAsClassmethod:
    class Child(Base):
        other_rule = classmethod(invariant.post(check))


class InvariantAsStaticmethod:
    class Child(Base):
        other_rule = staticmethod(invariant.post(check))


class InvariantWrappingClassmethod:
    class Child(Base):
        other_rule = invariant.post(classmethod(check))


class InvariantWrappingStaticmethod:
    class Child(Base):
        other_rule = invariant.post(staticmethod(check))


def notify(self):
    pass


# ``unittest.mock.MagicMock`` answers ``_invariant`` with another mock.
notify._invariant = "unknown"


class ChildWithUnknownMarker(Base):
    pass


ChildWithUnknownMarker.notify = notify


class EventSourcedChildWithPreOverride(Base, event_sourced=True):
    @invariant.pre
    def n_rule(self):
        pass


class TestInvariantOverride:
    def test_post_override_replaces_the_base_invariant(self, test_domain):
        test_domain.register(PostOverride)
        test_domain.init(traverse=False)

        assert (
            PostOverride._invariants["post"]["n_rule"] is vars(PostOverride)["n_rule"]
        )
        assert PostOverride(n=7).n == 7

        with pytest.raises(ValidationError) as exc:
            PostOverride(n=11)
        assert exc.value.messages == {"n": ["child: n must be at most 10"]}

    def test_override_holds_after_repeated_construction(self, test_domain):
        test_domain.register(PostOverride)
        test_domain.init(traverse=False)

        PostOverride(n=1)
        PostOverride(n=2)

        assert (
            PostOverride._invariants["post"]["n_rule"] is vars(PostOverride)["n_rule"]
        )
        assert PostOverride(n=7).n == 7

    def test_pre_override_replaces_the_base_post_invariant(self, test_domain):
        test_domain.register(PreOverride)
        test_domain.init(traverse=False)

        assert PreOverride._invariants["pre"]["n_rule"] is vars(PreOverride)["n_rule"]
        assert "n_rule" not in PreOverride._invariants["post"]
        assert PreOverride(n=7).n == 7

    def test_subclass_without_override_keeps_the_base_invariant(self, test_domain):
        test_domain.register(NoOverride)
        test_domain.init(traverse=False)

        assert NoOverride._invariants["post"]["n_rule"] is vars(Base)["n_rule"]
        with pytest.raises(ValidationError) as exc:
            NoOverride(n=7)
        assert exc.value.messages == {"n": ["base: n must be at most 5"]}

    def test_plain_method_shadowing_an_invariant_raises(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(PlainMethodShadow.Child)

        message = str(exc.value)
        assert "Child" in message
        assert "n_rule" in message
        assert "`Base`" in message

    def test_plain_method_shadowing_a_mid_level_override_names_its_class(
        self, test_domain
    ):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Leaf)

        message = str(exc.value)
        assert "Leaf" in message
        assert "n_rule" in message
        assert "`PostOverride`" in message

    def test_plain_method_with_a_new_name_raises_nothing(self, test_domain):
        test_domain.register(ChildWithNewMethodName)
        test_domain.init(traverse=False)

        assert set(ChildWithNewMethodName._invariants["post"]) == {"n_rule"}

    def test_new_invariant_keeps_the_inherited_one(self, test_domain):
        test_domain.register(ChildWithNewInvariant)
        test_domain.init(traverse=False)

        assert set(ChildWithNewInvariant._invariants["post"]) == {
            "n_rule",
            "other_rule",
        }

    def test_field_named_like_an_invariant_does_not_hide_it(self, test_domain):
        test_domain.register(ChildWithFieldNamedLikeInvariant)
        test_domain.init(traverse=False)

        assert (
            ChildWithFieldNamedLikeInvariant._invariants["post"]["n_rule"]
            is vars(Base)["n_rule"]
        )

    def test_plain_classmethod_shadowing_an_invariant_raises(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(PlainClassmethodShadow.Child)

        assert str(exc.value).startswith(
            "`Child.n_rule` shadows the invariant `n_rule` of `Base`"
        )

    def test_plain_mixin_before_the_base_raises_and_names_the_mixin(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(ChildWithPlainMixin)

        assert str(exc.value).startswith(
            "`Describing.n_rule` shadows the invariant `n_rule` of `Base`"
        )

    def test_framework_method_does_not_shadow_a_mixin_invariant(self, test_domain):
        test_domain.register(ChildWithExportingMixin)
        test_domain.init(traverse=False)

        assert (
            ChildWithExportingMixin._invariants["post"]["to_dict"]
            is vars(Exporting)["to_dict"]
        )

    @pytest.mark.parametrize(
        "wrapper, child",
        [
            pytest.param(classmethod, InvariantAsClassmethod.Child, id="classmethod"),
            pytest.param(
                staticmethod, InvariantAsStaticmethod.Child, id="staticmethod"
            ),
        ],
    )
    def test_invariant_declared_as_classmethod_or_staticmethod_raises(
        self, test_domain, wrapper, child
    ):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(child)

        assert str(exc.value) == (
            f"`Child.other_rule` is a {wrapper.__name__}. An invariant must be "
            "an instance method."
        )

    @pytest.mark.parametrize(
        "wrapper, child",
        [
            pytest.param(
                classmethod, InvariantWrappingClassmethod.Child, id="classmethod"
            ),
            pytest.param(
                staticmethod, InvariantWrappingStaticmethod.Child, id="staticmethod"
            ),
        ],
    )
    def test_invariant_wrapping_a_classmethod_or_staticmethod_raises(
        self, test_domain, wrapper, child
    ):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(child)

        assert str(exc.value) == (
            f"`Child.other_rule` is a {wrapper.__name__}. An invariant must be "
            "an instance method."
        )

    def test_unknown_marker_value_is_a_plain_attribute(self, test_domain):
        test_domain.register(ChildWithUnknownMarker)
        test_domain.init(traverse=False)

        assert ChildWithUnknownMarker._invariants == {
            "pre": {},
            "post": {"n_rule": vars(Base)["n_rule"]},
        }
        assert ChildWithUnknownMarker(n=1).n == 1


class TestEventSourcedInvariantOverride:
    def test_reconstitution_registers_the_override(self, test_domain):
        test_domain.register(EventSourcedChildWithPreOverride)
        test_domain.init(traverse=False)

        aggregate = EventSourcedChildWithPreOverride._create_for_reconstitution()

        assert (
            aggregate._invariants["pre"]["n_rule"]
            is vars(EventSourcedChildWithPreOverride)["n_rule"]
        )
        assert "n_rule" not in aggregate._invariants["post"]
