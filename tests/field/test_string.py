import bleach
import pytest

from protean import Aggregate, Domain, Event, ValueObject
from protean.core.aggregate import apply
from protean.domain.context import has_domain_context
from protean.exceptions import ConfigurationError, ValidationError
from protean.fields import FieldSpec, field


class RawVO(ValueObject):
    name: str | None = None


class RawVOWithSanitizeOff(ValueObject):
    name: str | None = field(sanitize=False, default=None)


class CleanVO(ValueObject):
    name: str | None = field(sanitize=True, default=None)


class NameVO(ValueObject):
    name: str | None = field(max_length=10, default=None)


class SanitizedNameVO(ValueObject):
    name: str | None = field(max_length=10, sanitize=True, default=None)


class SanitizedNameVOWithMaxLength9(ValueObject):
    name: str | None = field(max_length=9, sanitize=True, default=None)


class SanitizedNameVOWithMinLength8(ValueObject):
    name: str | None = field(min_length=8, max_length=50, sanitize=True, default=None)


class RequiredBodyVO(ValueObject):
    body: str = field(sanitize=True)


class SanitizedNameVOWithMinLength4(ValueObject):
    name: str | None = field(min_length=4, max_length=20, sanitize=True, default=None)


class SanitizedNameVOWithMaxLength20(ValueObject):
    name: str | None = field(max_length=20, sanitize=True, default=None)


class RawVOWithMaxLength10(ValueObject):
    name: str | None = field(max_length=10, default=None)


class SanitizedLabelAndNameVO(ValueObject):
    label: str = field(max_length=10, sanitize=True)
    name: str | None = field(max_length=10, sanitize=True, default=None)


class TextBodyVO(ValueObject):
    body: str | None = field(min_length=8, sanitize=True, default=None)


class ChoiceNameVO(ValueObject):
    name: str | None = field(
        choices=["Tom & Jerry", "Batman"], sanitize=True, default=None
    )


def test_sanitization_option_for_string_fields():
    # Unset by default (the framework default is False, resolved at validation).
    assert FieldSpec(str).sanitize is None
    assert FieldSpec(str, sanitize=True).sanitize is True
    assert FieldSpec(str, sanitize=False).sanitize is False


def test_that_unset_string_values_are_not_cleaned_by_default():
    vo = RawVO(name="an <script>evil()</script> example")
    # The framework default is False, so the raw input round-trips unchanged.
    assert vo.name == "an <script>evil()</script> example"


def test_that_explicit_sanitize_true_cleans():
    vo = CleanVO(name="an <script>evil()</script> example")
    assert vo.name == "an &lt;script&gt;evil()&lt;/script&gt; example"


def test_that_sanitization_can_be_explicitly_switched_off():
    vo = RawVOWithSanitizeOff(name="an <script>evil()</script> example")
    assert vo.name == "an <script>evil()</script> example"


@pytest.mark.no_test_domain
class TestDomainLevelSanitizeDefault:
    """``[field_defaults] sanitize`` applies to fields that leave ``sanitize`` unset.

    A field kwarg wins over the domain default, and the domain default wins over
    the framework default. The tests run ``Domain.init()`` so the real config path
    loads the setting. They build and enter their own domains, so
    ``no_test_domain`` stops the autouse ``test_domain`` fixture from initializing
    a default domain and its infrastructure for every case.
    """

    def _domain(self, sanitize_default=None):
        config = (
            {"field_defaults": {"sanitize": sanitize_default}}
            if sanitize_default is not None
            else {}
        )
        return Domain(name="SanitizeDefaults", config=config)

    def test_domain_default_true_sanitizes_an_unset_field(self):
        domain = self._domain(sanitize_default=True)
        try:
            domain.register(RawVO)
            domain.init(traverse=False)

            with domain.domain_context():
                vo = RawVO(name="an <script>evil()</script> example")
            assert vo.name == "an &lt;script&gt;evil()&lt;/script&gt; example"
        finally:
            domain.close()

    def test_field_kwarg_false_overrides_domain_default_true(self):
        domain = self._domain(sanitize_default=True)
        try:
            domain.register(RawVOWithSanitizeOff)
            domain.init(traverse=False)

            with domain.domain_context():
                vo = RawVOWithSanitizeOff(name="an <script>evil()</script> example")
            assert vo.name == "an <script>evil()</script> example"
        finally:
            domain.close()

    def test_field_kwarg_true_sanitizes_despite_domain_default_unset(self):
        domain = self._domain()  # no field_defaults key
        try:
            domain.register(CleanVO)
            domain.init(traverse=False)

            with domain.domain_context():
                vo = CleanVO(name="an <script>evil()</script> example")
            assert vo.name == "an &lt;script&gt;evil()&lt;/script&gt; example"
        finally:
            domain.close()

    def test_domain_default_absent_leaves_an_unset_field_raw(self):
        domain = self._domain()
        try:
            domain.register(RawVO)
            domain.init(traverse=False)

            assert domain.config["field_defaults"]["sanitize"] is False
            with domain.domain_context():
                vo = RawVO(name="an <script>evil()</script> example")
            assert vo.name == "an <script>evil()</script> example"
        finally:
            domain.close()

    def test_config_without_field_defaults_key_falls_back_to_false(self):
        # With no field_defaults section, the resolver does not raise. It uses the
        # framework default, which does not sanitize.
        domain = self._domain()
        try:
            domain.register(RawVO)
            domain.init(traverse=False)
            domain.config.pop("field_defaults", None)

            with domain.domain_context():
                vo = RawVO(name="an <script>evil()</script> example")
            assert vo.name == "an <script>evil()</script> example"
        finally:
            domain.close()

    def test_domain_default_true_reenforces_length_on_an_unset_field(self):
        # The domain default turns on cleaning for an unset field (always=False).
        # That field re-checks max_length on the sanitized value, as an explicit
        # ``sanitize=True`` field does (ADR-0026).
        domain = self._domain(sanitize_default=True)
        try:
            domain.register(NameVO)
            domain.init(traverse=False)

            with domain.domain_context():
                # Raw "&" * 6 is 6 characters, within max_length=10. Sanitized, it
                # grows to 30 characters, over the limit, so the domain-default path
                # rejects it.
                with pytest.raises(ValidationError) as exc:
                    NameVO(name="&" * 6)
                assert "after sanitization" in str(exc.value.messages["name"])

                vo = NameVO(name="a & b")
                assert vo.name == "a &amp; b"
        finally:
            domain.close()

    def test_domain_default_false_leaves_length_re_enforcement_off(self):
        # With the domain default off, an unset field bounds only the raw value.
        # No post-sanitize length check runs. The field accepts an input verbatim
        # even when cleaning would grow it past max_length.
        domain = self._domain(sanitize_default=False)
        try:
            domain.register(NameVO)
            domain.init(traverse=False)

            with domain.domain_context():
                vo = NameVO(name="&" * 6)
            assert vo.name == "&" * 6
        finally:
            domain.close()

    @pytest.mark.parametrize(
        "raw, sanitizes",
        [
            ("true", True),
            ("True", True),
            ("1", True),
            ("yes", True),
            ("on", True),
            ("false", False),
            ("False", False),
            ("0", False),
            ("no", False),
            ("off", False),
            ("", False),
        ],
    )
    def test_string_config_values_are_coerced_to_a_real_bool(self, raw, sanitizes):
        # Config env-var interpolation only ever yields strings, so a
        # ``[field_defaults] sanitize`` resolved from ``"${VAR|false}"`` arrives
        # as the string ``"false"``. A plain ``bool("false")`` reads True and
        # would silently sanitize, flipping the fail-open contract to
        # fail-closed. The value is parsed instead.
        domain = self._domain(sanitize_default=raw)
        try:
            domain.register(RawVO)
            domain.init(traverse=False)

            raw_html = "an <script>evil()</script> example"
            cleaned = "an &lt;script&gt;evil()&lt;/script&gt; example"
            with domain.domain_context():
                vo = RawVO(name=raw_html)
            assert vo.name == (cleaned if sanitizes else raw_html)
        finally:
            domain.close()

    def test_an_unrecognized_spelling_is_rejected_at_config_load(self):
        # A typo must not read as "do not sanitize": that turns an operator's
        # mistake into a silent fail-open on a security-relevant setting. The
        # config validator rejects it when the domain loads its config.
        with pytest.raises(ConfigurationError) as exc:
            self._domain(sanitize_default="maybe")
        assert "field_defaults.sanitize" in str(exc.value)

    def test_a_value_mutated_in_after_load_still_raises(self):
        # The config validator is the gate, but a config mutated in place after
        # load bypasses it. The field-level read raises rather than falling back
        # to "do not sanitize".
        domain = self._domain()
        try:
            domain.register(RawVO)
            domain.init(traverse=False)
            domain.config["field_defaults"]["sanitize"] = object()

            with domain.domain_context(), pytest.raises(ConfigurationError) as exc:
                RawVO(name="x")
            assert "field_defaults.sanitize" in str(exc.value)
        finally:
            domain.close()


@pytest.mark.no_test_domain
class TestSanitizeDefaultWithoutADomainContext:
    """An unset field does not clean when no domain is active.

    With no active domain there is no ``[field_defaults] sanitize`` to read, so
    the field uses the framework default. The autouse ``test_domain`` fixture
    pushes a domain context for every test, so ``no_test_domain`` turns it off.
    The tests then reach the path that a value object built outside a domain
    takes: a standalone script, a serializer, a user's own unit test.
    """

    def test_unset_field_stays_raw_with_no_active_domain(self):
        assert has_domain_context() is False

        vo = RawVO(name="an <script>evil()</script> example")
        assert vo.name == "an <script>evil()</script> example"

    def test_explicit_sanitize_true_still_cleans_with_no_active_domain(self):
        # An explicit kwarg does not consult the domain at all, so it cleans
        # whether or not a domain context is active.
        vo = CleanVO(name="an <script>evil()</script> example")
        assert vo.name == "an &lt;script&gt;evil()&lt;/script&gt; example"


class TestLengthBoundsEnforcedOnSanitizedValue:
    """Length bounds hold on the sanitized value, so an accepted value round-trips.

    ``bleach`` lengthens ``&`` to ``&amp;``. It also shortens input by stripping
    HTML comments and disallowed attributes. Without this check, a field could
    store a value that the same field rejects on serialization or event-sourced
    replay. The bounds are ``max_length``, ``min_length`` and the implicit
    ``min_length`` of a required field. The check runs only when the field
    cleans. Every field here sets ``sanitize=True`` for that reason
    (:issue:`#1253`).
    """

    def test_input_that_escapes_over_max_length_is_rejected(self):
        # Raw input is 6 characters, within max_length=10. Sanitized, it grows to
        # "&amp;" * 6 (30 characters), over the limit.
        with pytest.raises(ValidationError) as exc:
            SanitizedNameVO(name="&" * 6)

        assert "after sanitization" in str(exc.value.messages["name"])

    def test_max_length_error_reports_the_actual_sanitized_length(self):
        with pytest.raises(ValidationError) as exc:
            SanitizedNameVO(name="&" * 6)

        # Derive the expected length from bleach rather than hard-coding it, so
        # the test pins the reported value to the real sanitized length.
        sanitized_length = len(bleach.clean("&" * 6))
        message = str(exc.value.messages["name"])
        assert f"{sanitized_length} characters after sanitization" in message
        assert "max_length of 10" in message

    def test_sanitized_length_exactly_at_max_length_is_accepted(self):
        # "&" -> "&amp;" (5 chars), so "&&" sanitizes to exactly 10 characters.
        vo = SanitizedNameVO(name="&&")
        assert vo.name == "&amp;&amp;"
        assert len(vo.name) == 10

    def test_sanitized_length_one_over_max_length_is_rejected(self):
        # The boundary check must be a strict ``>``, which allows a length equal
        # to max_length.
        with pytest.raises(ValidationError):
            SanitizedNameVOWithMaxLength9(
                name="&&"
            )  # sanitizes to 10 characters, over max_length=9

    def test_input_that_shrinks_below_min_length_is_rejected(self):
        # Raw input is 26 characters, over min_length=8. bleach strips the
        # comment and leaves "hi" (2 characters), under the minimum.
        with pytest.raises(ValidationError) as exc:
            SanitizedNameVOWithMinLength8(name="hi<!-- padding comment -->")

        assert "below min_length of 8" in str(exc.value.messages["name"])

    def test_required_field_that_sanitizes_to_empty_is_rejected(self):
        # A required string has an implicit min_length of 1, and a comment-only
        # input sanitizes to the empty string.
        with pytest.raises(ValidationError):
            RequiredBodyVO(body="<!--nothing here-->")

    def test_value_that_fits_after_sanitization_is_accepted(self):
        vo = SanitizedNameVOWithMinLength4(name="Tom & Jerry")
        assert vo.name == "Tom &amp; Jerry"

    def test_accepted_value_round_trips_through_serialization(self):
        vo = SanitizedNameVOWithMaxLength20(name="Tom & Jerry")
        # The same field must accept the stored, already-escaped value. bleach is
        # idempotent, so the length stays stable across the round-trip.
        again = SanitizedNameVOWithMaxLength20(name=vo.name)
        assert again.name == vo.name

    def test_plain_over_max_length_still_rejected_by_core_constraint(self):
        with pytest.raises(ValidationError) as exc:
            SanitizedNameVO(name="a" * 11)

        # No escapable characters, so the core max_length constraint fires with
        # its standard message rather than the post-sanitization check.
        assert "at most 10 characters" in str(exc.value.messages["name"])

    def test_unsanitized_field_bounds_the_raw_value(self):
        # Cleaning would grow "&" * 6 past max_length=10. The field accepts it
        # because it does not clean.
        vo = RawVOWithMaxLength10(name="&" * 6)
        assert vo.name == "&" * 6

    def test_optional_sanitized_field_left_unset_is_accepted(self):
        # An optional sanitized field arrives as None, and the length check must
        # skip it instead of calling len() on None.
        vo = SanitizedLabelAndNameVO(label="x")
        assert vo.name is None

    def test_text_field_enforces_min_length_on_sanitized_value(self):
        # The Text half of the advertised contract: Text has no max_length, but
        # min_length is still enforced on the sanitized value.
        with pytest.raises(ValidationError):
            TextBodyVO(body="hi<!-- padding comment -->")

        vo = TextBodyVO(body="a real body")
        assert vo.body == "a real body"


class TestChoicesAreNotSanitized:
    """A ``choices`` field is never sanitized, even with ``sanitize=True``.

    Its value must match a declared choice exactly, and HTML-escaping would break
    that match (:issue:`#1253`).
    """

    def test_choice_value_with_escapable_chars_is_stored_verbatim(self):
        vo = ChoiceNameVO(name="Tom & Jerry")
        # Stored verbatim (not "Tom &amp; Jerry"), so it matches the choice.
        assert vo.name == "Tom & Jerry"

    def test_choice_value_round_trips(self):
        stored = ChoiceNameVO(name="Tom & Jerry").name
        # The same field accepts the stored value, which still matches a choice.
        assert ChoiceNameVO(name=stored).name == "Tom & Jerry"

    def test_non_choice_value_is_still_rejected(self):
        with pytest.raises(ValidationError):
            ChoiceNameVO(name="Superman")


class Renamed(Event, part_of="Counter"):
    counter_id: str
    name: str = field(max_length=50, sanitize=True)


class Counter(Aggregate, event_sourced=True):
    name: str | None = field(max_length=50, sanitize=True, default=None)

    @apply
    def on_renamed(self, event: Renamed) -> None:
        self.id = event.counter_id
        self.name = event.name


class TestEventSourcedReplayRoundTrip:
    """An event-sourced aggregate replays every sanitized value it accepted.

    The fields set ``sanitize=True`` because the framework default does not
    sanitize (:issue:`#1253`).
    """

    @pytest.fixture
    def counter(self, test_domain):
        test_domain.register(Counter)
        test_domain.register(Renamed)
        test_domain.init(traverse=False)

        return Counter, Renamed

    def test_value_with_escapable_chars_replays_cleanly(self, counter):
        Counter, Renamed = counter

        replayed = Counter.from_events([Renamed(counter_id="1", name="R&D <team>")])

        # The sanitized value survives reconstitution unchanged.
        assert replayed.name == "R&amp;D &lt;team&gt;"

    def test_event_serializes_and_deserializes_within_bounds(self, counter):
        _, Renamed = counter

        event = Renamed(counter_id="1", name="R&D <team>")
        payload = event.to_dict()
        restored = Renamed(counter_id=payload["counter_id"], name=payload["name"])
        assert restored.name == event.name

    def test_over_limit_value_is_rejected_at_event_creation(self, counter):
        _, Renamed = counter

        # 11 raw "&" escape to 55 characters. The event can never carry an
        # unreplayable value, so the write fails before it is stored.
        with pytest.raises(ValidationError) as exc:
            Renamed(counter_id="1", name="&" * 11)

        assert "after sanitization" in str(exc.value.messages["name"])
