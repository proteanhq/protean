"""A subclass replaces an inherited value object invariant only with an ``@invariant`` method."""

import pytest

from protean.core.entity import invariant
from protean.core.value_object import BaseValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Integer


class Base(BaseValueObject):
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
    class Child(Base):
        @invariant.pre
        def n_rule(self):
            pass

    test_domain.register(Child)
    test_domain.init(traverse=False)

    Child(n=1)
    assert Child._invariants["pre"]["n_rule"] is vars(Child)["n_rule"]
    assert "n_rule" not in Child._invariants["post"]
    assert Child(n=7).n == 7


def test_subclass_without_override_keeps_the_base_invariant(test_domain):
    class Child(Base):
        pass

    test_domain.register(Child)
    test_domain.init(traverse=False)

    assert Child._invariants["post"]["n_rule"] is vars(Base)["n_rule"]
    with pytest.raises(ValidationError) as exc:
        Child(n=7)
    assert exc.value.messages == {"n": ["base: n must be at most 5"]}


def test_plain_method_shadowing_an_invariant_raises(test_domain):
    class Child(Base):
        def n_rule(self):
            pass

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(Child)

    message = str(exc.value)
    assert "Child" in message
    assert "n_rule" in message
    assert "`Base`" in message


def test_unregistered_value_object_runs_the_override():
    class Child(Base):
        @invariant.post
        def n_rule(self):
            if self.n is not None and self.n > 10:
                raise ValidationError({"n": ["child: n must be at most 10"]})

    assert Child(n=7).n == 7
    with pytest.raises(ValidationError) as exc:
        Child(n=11)
    assert exc.value.messages == {"n": ["child: n must be at most 10"]}
