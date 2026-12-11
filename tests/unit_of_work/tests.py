from unittest.mock import Mock, patch

import pytest

from protean import UnitOfWork
from protean.exceptions import InvalidOperationError, TransactionError
from protean.utils import Processing

from .elements import Person, PersonRepository


class TestUnitOfWorkInitialization:
    def test_uow_can_be_initiated_with_context_manager(self, test_domain):
        with UnitOfWork() as uow:
            assert uow is not None
            assert uow.in_progress is True

    def test_uow_can_be_initiated_explicitly(self, test_domain):
        uow = UnitOfWork()
        assert uow is not None
        assert uow.in_progress is False

        uow.start()
        assert uow.in_progress is True

    def test_that_uow_throws_exception_on_commit_or_rollback_without_being_started(
        self, test_domain
    ):
        uow = UnitOfWork()

        with pytest.raises(InvalidOperationError):
            uow.commit()

        with pytest.raises(InvalidOperationError):
            uow.rollback()

    def test_that_uow_can_be_started_manually(self, test_domain):
        uow = UnitOfWork()

        uow.start()
        uow.commit()

        uow.start()
        uow.rollback()


class TestUnitOfWorkAdditionalCoverage:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Person)
        test_domain.register(PersonRepository, part_of=Person)
        test_domain.init(traverse=False)

    def test_context_manager_with_exception_triggers_rollback(self, test_domain):
        repo = test_domain.repository_for(Person)

        rollback_called = False
        original_rollback = UnitOfWork.rollback

        def tracking_rollback(self_uow):
            nonlocal rollback_called
            rollback_called = True
            original_rollback(self_uow)

        with patch.object(UnitOfWork, "rollback", tracking_rollback):
            try:
                with UnitOfWork():
                    person = Person(first_name="Jane", last_name="Doe")
                    repo.add(person)
                    raise RuntimeError("Test exception")
            except RuntimeError:
                pass

            assert rollback_called

    def test_context_manager_commit_failure_triggers_rollback(self, test_domain):
        repo = test_domain.repository_for(Person)

        rollback_called = False
        original_rollback = UnitOfWork.rollback

        def tracking_rollback(self_uow):
            nonlocal rollback_called
            rollback_called = True
            original_rollback(self_uow)

        with patch.object(UnitOfWork, "rollback", tracking_rollback):
            with (
                patch.object(
                    UnitOfWork, "commit", side_effect=TransactionError("Commit failed")
                ),
                pytest.raises(TransactionError),
                UnitOfWork(),
            ):
                person = Person(first_name="Jane", last_name="Doe")
                repo.add(person)

            assert rollback_called

    def test_register_message_functionality(self, test_domain):
        uow = UnitOfWork()

        assert len(uow._messages_to_dispatch) == 0

        uow.register_message("test_stream", {"data": "test"})

        assert len(uow._messages_to_dispatch) == 1
        assert uow._messages_to_dispatch[0] == (
            "test_stream",
            {"data": "test"},
            None,
        )

        uow.register_message("another_stream", {"other": "data"}, broker_name="redis")

        assert len(uow._messages_to_dispatch) == 2
        assert uow._messages_to_dispatch[1] == (
            "another_stream",
            {"other": "data"},
            "redis",
        )

    def test_message_dispatching_to_brokers(self, test_domain):
        uow = UnitOfWork()
        uow.start()

        # A message with no broker name goes to the "default" broker.
        uow.register_message("test_stream", {"data": "default"})
        uow.register_message("test_stream", {"data": "redis"}, broker_name="redis")

        mock_broker1 = Mock()
        mock_broker1._subscribers = {"test_stream": [Mock()]}
        mock_broker2 = Mock()
        mock_broker2._subscribers = {"test_stream": [Mock()]}
        test_domain.brokers = {"default": mock_broker1, "redis": mock_broker2}

        uow.commit()

        mock_broker1.publish.assert_called_once_with("test_stream", {"data": "default"})
        mock_broker2.publish.assert_called_once_with("test_stream", {"data": "redis"})

    def test_sync_event_processing(self, test_domain):
        test_domain.config["event_processing"] = Processing.SYNC.value

        mock_handler1 = Mock()
        mock_handler2 = Mock()
        mock_handler1._handle = Mock()
        mock_handler2._handle = Mock()

        mock_event = Mock()
        mock_event.__class__ = Mock()
        mock_event.__class__.__type__ = "TestEvent.v1"
        # The commit records the event class name in the access log.
        mock_event.__class__.__name__ = "TestEvent"
        mock_event._metadata = Mock()
        mock_event._metadata.id = "test-event-1"
        mock_event.to_dict = Mock(return_value={"test": "data"})

        with patch.object(
            test_domain, "handlers_for", return_value=[mock_handler1, mock_handler2]
        ):
            # A Mock event cannot be serialized, so the store append is patched out.
            with patch.object(test_domain.event_store, "append"):
                uow = UnitOfWork()
                uow.start()

                mock_item = Mock()
                mock_item._events = [mock_event]
                mock_item.meta_.is_event_sourced = False
                mock_item._version = 0
                uow._identity_map["default"][(Mock, "test-id")] = mock_item
                uow._saved.add(("default", Mock, "test-id"))

                uow.commit()

                mock_handler1._handle.assert_called_once_with(mock_event)
                mock_handler2._handle.assert_called_once_with(mock_event)
