"""Text sanitization, tested through domain objects.

A field of the text kind with no ``sanitize=`` kwarg stores the raw input, because the
framework default is ``sanitize=False``. ``test_string.py`` holds the full
precedence matrix. The domain-default tests here cover Text, which reaches the
sanitization branch through its own ``field_kind``.
"""

import pytest

from protean import Domain, ValueObject
from protean.fields import FieldSpec


class RawVO(ValueObject):
    content = FieldSpec(str, field_kind="text")


class CleanVO(ValueObject):
    content = FieldSpec(str, field_kind="text", sanitize=True)


class RawVOWithSanitizeFalse(ValueObject):
    content = FieldSpec(str, field_kind="text", sanitize=False)


def test_sanitization_option_for_text_fields():
    # Unset by default (the framework default is False, resolved at validation).
    assert FieldSpec(str, field_kind="text").sanitize is None
    assert FieldSpec(str, field_kind="text", sanitize=True).sanitize is True
    assert FieldSpec(str, field_kind="text", sanitize=False).sanitize is False


def test_that_unset_text_values_are_not_cleaned_by_default():
    vo = RawVO(content="an <script>evil()</script> example")
    assert vo.content == "an <script>evil()</script> example"


def test_that_explicit_sanitize_true_cleans():
    vo = CleanVO(content="an <script>evil()</script> example")
    assert vo.content == "an &lt;script&gt;evil()&lt;/script&gt; example"


def test_that_sanitization_can_be_explicitly_switched_off():
    vo = RawVOWithSanitizeFalse(content="an <script>evil()</script> example")
    assert vo.content == "an <script>evil()</script> example"


@pytest.mark.no_test_domain
class TestDomainLevelSanitizeDefaultForText:
    """Text honours ``[field_defaults] sanitize`` through ``field_kind == "text"``.

    String resolves through ``"standard"``, a different branch. The String tests
    alone could pass while Text ignored the domain default. The tests build
    and enter their own domains, so ``no_test_domain`` stops the autouse fixture
    from initializing an unrelated one.
    """

    def _domain(self, sanitize_default=None):
        config = (
            {"field_defaults": {"sanitize": sanitize_default}}
            if sanitize_default is not None
            else {}
        )
        return Domain(name="TextSanitizeDefaults", config=config)

    def test_domain_default_true_sanitizes_an_unset_text_field(self):
        domain = self._domain(sanitize_default=True)
        try:
            domain.register(RawVO)
            domain.init(traverse=False)

            with domain.domain_context():
                vo = RawVO(content="an <script>evil()</script> example")
            assert vo.content == "an &lt;script&gt;evil()&lt;/script&gt; example"
        finally:
            domain.close()

    def test_field_kwarg_false_overrides_domain_default_true(self):
        domain = self._domain(sanitize_default=True)
        try:
            domain.register(RawVOWithSanitizeFalse)
            domain.init(traverse=False)

            with domain.domain_context():
                vo = RawVOWithSanitizeFalse(
                    content="an <script>evil()</script> example"
                )
            assert vo.content == "an <script>evil()</script> example"
        finally:
            domain.close()

    def test_domain_default_absent_leaves_an_unset_text_field_raw(self):
        domain = self._domain()
        try:
            domain.register(RawVO)
            domain.init(traverse=False)

            with domain.domain_context():
                vo = RawVO(content="an <script>evil()</script> example")
            assert vo.content == "an <script>evil()</script> example"
        finally:
            domain.close()
