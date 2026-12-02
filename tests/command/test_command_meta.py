import inspect
import warnings
from uuid import uuid4

import pytest

from protean._deprecation import (
    ProteanDeprecationWarning,
    RemovedInProtean019Warning,
)
from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.event import BaseEvent
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.fields import String
from protean.fields.basic import Identifier


class User(BaseAggregate):
    id: Identifier(identifier=True)
    email: String()
    name: String()


class Register(BaseCommand):
    user_id: Identifier(identifier=True)
    email: String()
    name: String()


def test_command_definition_without_aggregate_or_stream(test_domain):
    test_domain.register(User, event_sourced=True)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(Register)

    assert (
        exc.value.args[0]
        == "Command `Register` needs to be associated with an aggregate or a stream"
    )


def test_that_abstract_commands_can_be_defined_without_aggregate_or_stream(test_domain):
    class AbstractCommand(BaseCommand):
        foo: String()

    try:
        test_domain.register(AbstractCommand, abstract=True)
    except Exception:
        pytest.fail(
            "Abstract commands should be definable without being associated with an aggregate or a stream"
        )


def test_that_abstract_commands_cannot_be_instantiated(test_domain):
    class AbstractCommand(BaseCommand):
        foo: String()

    test_domain.register(AbstractCommand, abstract=True)
    test_domain.init(traverse=False)

    with pytest.raises(NotSupportedError) as exc:
        AbstractCommand(foo="bar")

    assert exc.value.args[0] == (
        "AbstractCommand class has been marked abstract and cannot be instantiated"
    )


def test_that_truthy_abstract_flag_also_refuses_command_instantiation(test_domain):
    class AbstractCommand(BaseCommand):
        foo: String()

    test_domain.register(AbstractCommand, abstract=1)
    test_domain.init(traverse=False)

    with pytest.raises(NotSupportedError) as exc:
        AbstractCommand(foo="bar")

    assert exc.value.args[0] == (
        "AbstractCommand class has been marked abstract and cannot be instantiated"
    )


def test_that_concrete_subclass_of_abstract_command_can_be_instantiated(test_domain):
    class AbstractCommand(BaseCommand):
        foo: String()

    class ConcreteCommand(AbstractCommand):
        bar: String()

    test_domain.register(User)
    test_domain.register(AbstractCommand, abstract=True)
    test_domain.register(ConcreteCommand, part_of=User)
    test_domain.init(traverse=False)

    command = ConcreteCommand(foo="foo-value", bar="bar-value")

    assert command.foo == "foo-value"
    assert command.bar == "bar-value"


@pytest.mark.eventstore
def test_command_associated_with_aggregate(test_domain):
    test_domain.register(User, event_sourced=True)
    test_domain.register(Register, part_of=User)
    test_domain.init(traverse=False)

    identifier = str(uuid4())
    test_domain.process(
        Register(
            user_id=identifier,
            email="john.doe@gmail.com",
            name="John Doe",
        )
    )

    messages = test_domain.event_store.read("test::user:command")

    assert len(messages) == 1
    assert messages[0].metadata.headers.stream == f"test::user:command-{identifier}"


@pytest.mark.eventstore
def test_command_associated_with_aggregate_with_custom_stream_name(test_domain):
    test_domain.register(User, event_sourced=True, stream_category="foo")
    test_domain.register(Register, part_of=User)
    test_domain.init(traverse=False)

    identifier = str(uuid4())
    test_domain.process(
        Register(
            user_id=identifier,
            email="john.doe@gmail.com",
            name="John Doe",
        )
    )

    messages = test_domain.event_store.read("test::foo:command")

    assert len(messages) == 1
    assert messages[0].metadata.headers.stream == f"test::foo:command-{identifier}"


def test_aggregate_cluster_of_event(test_domain):
    test_domain.register(User, event_sourced=True)
    test_domain.register(Register, part_of=User)
    test_domain.init(traverse=False)

    assert Register.meta_.aggregate_cluster == User


class TestDeprecatedCommandOptions:
    @staticmethod
    def _deprecation_messages(record):
        """Return the messages of the ``RemovedInProtean019Warning`` warnings only.

        A test then reads the right message even when an unrelated warning fires first.
        """
        return [
            str(w.message)
            for w in record
            if issubclass(w.category, RemovedInProtean019Warning)
        ]

    def test_published_option_warns_on_decorator_path(self, test_domain):
        with pytest.warns(RemovedInProtean019Warning) as record:

            @test_domain.command(part_of=User, published=True)
            class Approve(BaseCommand):
                user_id: Identifier(identifier=True)

        messages = self._deprecation_messages(record)
        assert any("published" in m and "v0.19.0" in m for m in messages)

    def _only_deprecation_warning(self, caught):
        matching = [
            w for w in caught if issubclass(w.category, RemovedInProtean019Warning)
        ]
        assert len(matching) == 1
        return matching[0]

    def test_decorator_warning_names_the_user_line(self, test_domain):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            expected_line = inspect.currentframe().f_lineno + 2

            @test_domain.command(part_of=User, published=True)
            class Approve(BaseCommand):
                user_id: Identifier(identifier=True)

        warning = self._only_deprecation_warning(caught)
        assert warning.filename == __file__
        assert warning.lineno == expected_line

    def test_register_warning_names_the_user_line(self, test_domain):
        class Suspend(BaseCommand):
            user_id: Identifier(identifier=True)

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            expected_line = inspect.currentframe().f_lineno + 1
            test_domain.register(Suspend, part_of=User, published=True)

        warning = self._only_deprecation_warning(caught)
        assert warning.filename == __file__
        assert warning.lineno == expected_line

    def test_direct_call_warning_names_the_user_line(self, test_domain):
        class Revoke(BaseCommand):
            user_id: Identifier(identifier=True)

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            expected_line = inspect.currentframe().f_lineno + 1
            test_domain.command(Revoke, part_of=User, published=True)

        warning = self._only_deprecation_warning(caught)
        assert warning.filename == __file__
        assert warning.lineno == expected_line

    def test_published_option_warns_on_register_path(self, test_domain):
        class Suspend(BaseCommand):
            user_id: Identifier(identifier=True)

        with pytest.warns(RemovedInProtean019Warning):
            test_domain.register(Suspend, part_of=User, published=True)

    def test_falsy_deprecated_option_still_warns(self, test_domain):
        # Registration warns when the option is present (``opt in opts``), whatever
        # its value. A refactor to ``if opts.get(opt)`` would drop the warning for
        # ``published=False``.
        class Archive(BaseCommand):
            user_id: Identifier(identifier=True)

        with pytest.warns(RemovedInProtean019Warning) as record:
            test_domain.register(Archive, part_of=User, published=False)

        messages = self._deprecation_messages(record)
        assert any("published" in m for m in messages)
        assert getattr(Archive.meta_, "published", None) is None

    def test_deprecated_option_is_dropped_and_inert(self, test_domain):
        class Rename(BaseCommand):
            user_id: Identifier(identifier=True)

        with pytest.warns(RemovedInProtean019Warning):
            test_domain.register(Rename, part_of=User, published=True)

        assert getattr(Rename.meta_, "published", None) is None
        assert Rename.meta_.part_of == User

    def test_command_with_dropped_options_survives_message_conversion(
        self, test_domain
    ):
        # ``Message.from_domain_object`` reads ``meta_.is_fact_event`` only when
        # ``kind == EVENT``. This round trip converts a command to a message after
        # Protean strips ``published``.
        from protean.utils.eventing import Message

        class Cancel(BaseCommand):
            user_id: Identifier(identifier=True)

        test_domain.register(User, event_sourced=True)
        with pytest.warns(RemovedInProtean019Warning):
            test_domain.register(Cancel, part_of=User, published=True)
        test_domain.init(traverse=False)

        with test_domain.domain_context():
            identifier = str(uuid4())
            command = Cancel(user_id=identifier)
            message = Message.from_domain_object(command)
            restored = message.to_domain_object()

        assert message.metadata.domain.kind == "COMMAND"
        assert restored.user_id == identifier

    def test_protean_check_flags_deprecated_option(self, test_domain):
        # The runtime warning fires only at registration, so ``command_factory``
        # records the dropped options. The IR builder reports them as a
        # ``DEPRECATED_OPTION`` diagnostic, which ``protean check`` shows.
        from protean.ir.builder import IRBuilder

        class Freeze(BaseCommand):
            user_id: Identifier(identifier=True)

        test_domain.register(User, event_sourced=True)
        with pytest.warns(RemovedInProtean019Warning):
            test_domain.register(Freeze, part_of=User, published=True)
        test_domain.init(traverse=False)

        ir = IRBuilder(test_domain).build()
        option_diags = [
            d for d in ir["diagnostics"] if d["code"] == "DEPRECATED_OPTION"
        ]

        assert len(option_diags) == 1
        assert option_diags[0]["level"] == "warning"
        assert "published" in option_diags[0]["message"]
        assert "v0.19.0" in option_diags[0]["message"]
        assert "v1.0.0" not in option_diags[0]["message"]
        assert "v0.19.0" in option_diags[0]["rule"]["rationale"]

    def test_clean_command_emits_no_deprecation_warning(self, test_domain):
        with warnings.catch_warnings():
            warnings.simplefilter("error", ProteanDeprecationWarning)

            class Activate(BaseCommand):
                user_id: Identifier(identifier=True)

            test_domain.register(Activate, part_of=User)

        assert getattr(Activate.meta_, "published", None) is None

    def test_clean_command_emits_no_check_diagnostic(self, test_domain):
        from protean.ir.builder import IRBuilder

        class Enable(BaseCommand):
            user_id: Identifier(identifier=True)

        test_domain.register(User, event_sourced=True)
        test_domain.register(Enable, part_of=User)
        test_domain.init(traverse=False)

        ir = IRBuilder(test_domain).build()
        assert not any(d["code"] == "DEPRECATED_OPTION" for d in ir["diagnostics"])

    def test_deprecated_options_marker_is_cleared_on_re_registration(self, test_domain):
        # ``derive_element_class`` changes a ``BaseCommand`` subclass in place.
        # ``command_factory`` sets ``_deprecated_options`` on the first
        # registration. It must clear ``_deprecated_options`` on a later registration
        # without deprecated options.
        class Suspend(BaseCommand):
            user_id: Identifier(identifier=True)

        test_domain.register(User, event_sourced=True)
        with pytest.warns(RemovedInProtean019Warning):
            test_domain.register(Suspend, part_of=User, published=True)

        assert Suspend._deprecated_options == ("published",)

        with warnings.catch_warnings():
            warnings.simplefilter("error", ProteanDeprecationWarning)
            test_domain.register(Suspend, part_of=User)

        assert Suspend._deprecated_options == ()

    def test_events_are_unaffected_by_command_deprecation(self, test_domain):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")

            class OrderPlaced(BaseEvent):
                order_id: Identifier(identifier=True)

            test_domain.register(OrderPlaced, part_of=User, published=True)

        assert not any(isinstance(w.message, ProteanDeprecationWarning) for w in caught)
        assert OrderPlaced.meta_.published is True
