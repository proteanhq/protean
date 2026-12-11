import bleach
import pytest

from protean import Domain
from protean.core.aggregate import BaseAggregate, apply
from protean.core.event import BaseEvent
from protean.core.value_object import BaseValueObject
from protean.domain.context import has_domain_context
from protean.exceptions import ConfigurationError, ValidationError
from protean.fields import Identifier, String, Text


def test_sanitization_option_for_string_fields():
    # Unset by default (the framework default is False, resolved at validation).
    assert String().sanitize is None
    assert String(sanitize=True).sanitize is True
    assert String(sanitize=False).sanitize is False


def test_that_unset_string_values_are_not_cleaned_by_default():
    class RawVO(BaseValueObject):
        name = String()

    vo = RawVO(name="an <script>evil()</script> example")
    # The framework default is False, so the raw input round-trips unchanged.
    assert vo.name == "an <script>evil()</script> example"


def test_that_explicit_sanitize_true_cleans():
    class CleanVO(BaseValueObject):
        name = String(sanitize=True)

    vo = CleanVO(name="an <script>evil()</script> example")
    assert vo.name == "an &lt;script&gt;evil()&lt;/script&gt; example"


def test_that_sanitization_can_be_explicitly_switched_off():
    class RawVO(BaseValueObject):
        name = String(sanitize=False)

    vo = RawVO(name="an <script>evil()</script> example")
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
        class RawVO(BaseValueObject):
            name = String()

        domain = self._domain(sanitize_default=True)
        domain.register(RawVO)
        domain.init(traverse=False)

        with domain.domain_context():
            vo = RawVO(name="an <script>evil()</script> example")
        assert vo.name == "an &lt;script&gt;evil()&lt;/script&gt; example"

    def test_field_kwarg_false_overrides_domain_default_true(self):
        class RawVO(BaseValueObject):
            name = String(sanitize=False)

        domain = self._domain(sanitize_default=True)
        domain.register(RawVO)
        domain.init(traverse=False)

        with domain.domain_context():
            vo = RawVO(name="an <script>evil()</script> example")
        assert vo.name == "an <script>evil()</script> example"

    def test_field_kwarg_true_sanitizes_despite_domain_default_unset(self):
        class CleanVO(BaseValueObject):
            name = String(sanitize=True)

        domain = self._domain()  # no field_defaults key
        domain.register(CleanVO)
        domain.init(traverse=False)

        with domain.domain_context():
            vo = CleanVO(name="an <script>evil()</script> example")
        assert vo.name == "an &lt;script&gt;evil()&lt;/script&gt; example"

    def test_domain_default_absent_leaves_an_unset_field_raw(self):
        class RawVO(BaseValueObject):
            name = String()

        domain = self._domain()
        domain.register(RawVO)
        domain.init(traverse=False)

        assert domain.config["field_defaults"]["sanitize"] is False
        with domain.domain_context():
            vo = RawVO(name="an <script>evil()</script> example")
        assert vo.name == "an <script>evil()</script> example"

    def test_config_without_field_defaults_key_falls_back_to_false(self):
        # With no field_defaults section, the resolver does not raise. It uses the
        # framework default, which does not sanitize.
        class RawVO(BaseValueObject):
            name = String()

        domain = self._domain()
        domain.register(RawVO)
        domain.init(traverse=False)
        domain.config.pop("field_defaults", None)

        with domain.domain_context():
            vo = RawVO(name="an <script>evil()</script> example")
        assert vo.name == "an <script>evil()</script> example"

    def test_domain_default_true_reenforces_length_on_an_unset_field(self):
        # The domain default turns on cleaning for an unset field (always=False).
        # That field re-checks max_length on the sanitized value, as an explicit
        # ``sanitize=True`` field does (ADR-0026).
        class NameVO(BaseValueObject):
            name = String(max_length=10)

        domain = self._domain(sanitize_default=True)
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

    def test_domain_default_false_leaves_length_re_enforcement_off(self):
        # With the domain default off, an unset field bounds only the raw value.
        # No post-sanitize length check runs. The field accepts an input verbatim
        # even when cleaning would grow it past max_length.
        class NameVO(BaseValueObject):
            name = String(max_length=10)

        domain = self._domain(sanitize_default=False)
        domain.register(NameVO)
        domain.init(traverse=False)

        with domain.domain_context():
            vo = NameVO(name="&" * 6)
        assert vo.name == "&" * 6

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
        class RawVO(BaseValueObject):
            name = String()

        domain = self._domain(sanitize_default=raw)
        domain.register(RawVO)
        domain.init(traverse=False)

        raw_html = "an <script>evil()</script> example"
        cleaned = "an &lt;script&gt;evil()&lt;/script&gt; example"
        with domain.domain_context():
            vo = RawVO(name=raw_html)
        assert vo.name == (cleaned if sanitizes else raw_html)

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
        class RawVO(BaseValueObject):
            name = String()

        domain = self._domain()
        domain.register(RawVO)
        domain.init(traverse=False)
        domain.config["field_defaults"]["sanitize"] = object()

        with domain.domain_context(), pytest.raises(ConfigurationError) as exc:
            RawVO(name="x")
        assert "field_defaults.sanitize" in str(exc.value)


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

        class RawVO(BaseValueObject):
            name = String()

        vo = RawVO(name="an <script>evil()</script> example")
        assert vo.name == "an <script>evil()</script> example"

    def test_explicit_sanitize_true_still_cleans_with_no_active_domain(self):
        # An explicit kwarg does not consult the domain at all, so it cleans
        # whether or not a domain context is active.
        class CleanVO(BaseValueObject):
            name = String(sanitize=True)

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
        class NameVO(BaseValueObject):
            name = String(max_length=10, sanitize=True)

        # Raw input is 6 characters, within max_length=10. Sanitized, it grows to
        # "&amp;" * 6 (30 characters), over the limit.
        with pytest.raises(ValidationError) as exc:
            NameVO(name="&" * 6)

        assert "after sanitization" in str(exc.value.messages["name"])

    def test_max_length_error_reports_the_actual_sanitized_length(self):
        class NameVO(BaseValueObject):
            name = String(max_length=10, sanitize=True)

        with pytest.raises(ValidationError) as exc:
            NameVO(name="&" * 6)

        # Derive the expected length from bleach rather than hard-coding it, so
        # the test pins the reported value to the real sanitized length.
        sanitized_length = len(bleach.clean("&" * 6))
        message = str(exc.value.messages["name"])
        assert f"{sanitized_length} characters after sanitization" in message
        assert "max_length of 10" in message

    def test_sanitized_length_exactly_at_max_length_is_accepted(self):
        class NameVO(BaseValueObject):
            name = String(max_length=10, sanitize=True)

        # "&" -> "&amp;" (5 chars), so "&&" sanitizes to exactly 10 characters.
        vo = NameVO(name="&&")
        assert vo.name == "&amp;&amp;"
        assert len(vo.name) == 10

    def test_sanitized_length_one_over_max_length_is_rejected(self):
        # The boundary check must be a strict ``>``, which allows a length equal
        # to max_length.
        class NameVO(BaseValueObject):
            name = String(max_length=9, sanitize=True)

        with pytest.raises(ValidationError):
            NameVO(name="&&")  # sanitizes to 10 characters, over max_length=9

    def test_input_that_shrinks_below_min_length_is_rejected(self):
        class NameVO(BaseValueObject):
            name = String(min_length=8, max_length=50, sanitize=True)

        # Raw input is 26 characters, over min_length=8. bleach strips the
        # comment and leaves "hi" (2 characters), under the minimum.
        with pytest.raises(ValidationError) as exc:
            NameVO(name="hi<!-- padding comment -->")

        assert "below min_length of 8" in str(exc.value.messages["name"])

    def test_required_field_that_sanitizes_to_empty_is_rejected(self):
        class BodyVO(BaseValueObject):
            body = String(required=True, sanitize=True)

        # A required string has an implicit min_length of 1, and a comment-only
        # input sanitizes to the empty string.
        with pytest.raises(ValidationError):
            BodyVO(body="<!--nothing here-->")

    def test_value_that_fits_after_sanitization_is_accepted(self):
        class NameVO(BaseValueObject):
            name = String(min_length=4, max_length=20, sanitize=True)

        vo = NameVO(name="Tom & Jerry")
        assert vo.name == "Tom &amp; Jerry"

    def test_accepted_value_round_trips_through_serialization(self):
        class NameVO(BaseValueObject):
            name = String(max_length=20, sanitize=True)

        vo = NameVO(name="Tom & Jerry")
        # The same field must accept the stored, already-escaped value. bleach is
        # idempotent, so the length stays stable across the round-trip.
        again = NameVO(name=vo.name)
        assert again.name == vo.name

    def test_plain_over_max_length_still_rejected_by_core_constraint(self):
        class NameVO(BaseValueObject):
            name = String(max_length=10, sanitize=True)

        with pytest.raises(ValidationError) as exc:
            NameVO(name="a" * 11)

        # No escapable characters, so the core max_length constraint fires with
        # its standard message rather than the post-sanitization check.
        assert "at most 10 characters" in str(exc.value.messages["name"])

    def test_unsanitized_field_bounds_the_raw_value(self):
        class RawVO(BaseValueObject):
            name = String(max_length=10)

        # Cleaning would grow "&" * 6 past max_length=10. The field accepts it
        # because it does not clean.
        vo = RawVO(name="&" * 6)
        assert vo.name == "&" * 6

    def test_optional_sanitized_field_left_unset_is_accepted(self):
        class NameVO(BaseValueObject):
            label = String(max_length=10, required=True, sanitize=True)
            name = String(max_length=10, required=False, sanitize=True)

        # An optional sanitized field arrives as None, and the length check must
        # skip it instead of calling len() on None.
        vo = NameVO(label="x")
        assert vo.name is None

    def test_text_field_enforces_min_length_on_sanitized_value(self):
        # The Text half of the advertised contract: Text has no max_length, but
        # min_length is still enforced on the sanitized value.
        class BodyVO(BaseValueObject):
            body = Text(min_length=8, sanitize=True)

        with pytest.raises(ValidationError):
            BodyVO(body="hi<!-- padding comment -->")

        vo = BodyVO(body="a real body")
        assert vo.body == "a real body"


class TestChoicesAreNotSanitized:
    """A ``choices`` field is never sanitized, even with ``sanitize=True``.

    Its value must match a declared choice exactly, and HTML-escaping would break
    that match (:issue:`#1253`).
    """

    def test_choice_value_with_escapable_chars_is_stored_verbatim(self):
        class NameVO(BaseValueObject):
            name = String(choices=["Tom & Jerry", "Batman"], sanitize=True)

        vo = NameVO(name="Tom & Jerry")
        # Stored verbatim (not "Tom &amp; Jerry"), so it matches the choice.
        assert vo.name == "Tom & Jerry"

    def test_choice_value_round_trips(self):
        class NameVO(BaseValueObject):
            name = String(choices=["Tom & Jerry", "Batman"], sanitize=True)

        stored = NameVO(name="Tom & Jerry").name
        # The same field accepts the stored value, which still matches a choice.
        assert NameVO(name=stored).name == "Tom & Jerry"

    def test_non_choice_value_is_still_rejected(self):
        class NameVO(BaseValueObject):
            name = String(choices=["Tom & Jerry", "Batman"], sanitize=True)

        with pytest.raises(ValidationError):
            NameVO(name="Superman")


class TestEventSourcedReplayRoundTrip:
    """An event-sourced aggregate replays every sanitized value it accepted.

    The fields set ``sanitize=True`` because the framework default does not
    sanitize (:issue:`#1253`).
    """

    @pytest.fixture
    def counter(self, test_domain):
        class Renamed(BaseEvent):
            counter_id = Identifier(required=True)
            name = String(max_length=50, required=True, sanitize=True)

        class Counter(BaseAggregate):
            name = String(max_length=50, sanitize=True)

            @apply
            def on_renamed(self, event: Renamed) -> None:
                self.name = event.name

        test_domain.register(Counter, event_sourced=True)
        test_domain.register(Renamed, part_of=Counter)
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
