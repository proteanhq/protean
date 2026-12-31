"""A subclass replaces an inherited value object invariant only with an ``@invariant`` method."""

import pytest

from protean import ValueObject
from protean.core.entity import invariant
from protean.exceptions import IncorrectUsageError, ValidationError


class Base(ValueObject):
    n: int | None = None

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


class Child(Base):
    def n_rule(self):
        pass


class UnregisteredPostOverride(Base):
    @invariant.post
    def n_rule(self):
        if self.n is not None and self.n > 10:
            raise ValidationError({"n": ["child: n must be at most 10"]})


def test_post_override_replaces_the_base_invariant(test_domain):
    test_domain.register(PostOverride)
    test_domain.init(traverse=False)

    PostOverride(n=1)
    assert PostOverride._invariants["post"]["n_rule"] is vars(PostOverride)["n_rule"]
    assert PostOverride(n=7).n == 7

    with pytest.raises(ValidationError) as exc:
        PostOverride(n=11)
    assert exc.value.messages == {"n": ["child: n must be at most 10"]}


def test_pre_override_replaces_the_base_post_invariant(test_domain):
    test_domain.register(PreOverride)
    test_domain.init(traverse=False)

    PreOverride(n=1)
    assert PreOverride._invariants["pre"]["n_rule"] is vars(PreOverride)["n_rule"]
    assert "n_rule" not in PreOverride._invariants["post"]
    assert PreOverride(n=7).n == 7


def test_subclass_without_override_keeps_the_base_invariant(test_domain):
    test_domain.register(NoOverride)
    test_domain.init(traverse=False)

    assert NoOverride._invariants["post"]["n_rule"] is vars(Base)["n_rule"]
    with pytest.raises(ValidationError) as exc:
        NoOverride(n=7)
    assert exc.value.messages == {"n": ["base: n must be at most 5"]}


def test_plain_method_shadowing_an_invariant_raises(test_domain):
    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(Child)

    message = str(exc.value)
    assert "Child" in message
    assert "n_rule" in message
    assert "`Base`" in message


def test_unregistered_value_object_runs_the_override():
    assert UnregisteredPostOverride(n=7).n == 7
    with pytest.raises(ValidationError) as exc:
        UnregisteredPostOverride(n=11)
    assert exc.value.messages == {"n": ["child: n must be at most 10"]}


def test_unregistered_value_object_with_a_shadowed_invariant_raises_when_built():
    class Unregistered(Base):
        def n_rule(self):
            pass

    with pytest.raises(IncorrectUsageError, match="shadows the invariant `n_rule`"):
        Unregistered(n=1)


def test_unregistered_value_object_with_a_class_method_invariant_raises_when_built():
    class Unregistered(ValueObject):
        n: int | None = None

        @invariant.post
        @classmethod
        def n_rule(cls):
            pass

    with pytest.raises(IncorrectUsageError, match="n_rule"):
        Unregistered(n=1)
