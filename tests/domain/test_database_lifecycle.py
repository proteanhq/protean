import pytest

from protean.domain import Domain
from protean.exceptions import ConfigurationError


class TestHasOutboxProperty:
    @pytest.mark.no_test_domain
    def test_returns_true_when_subscription_type_is_stream(self):
        domain = Domain(name="Test")
        domain.config["server"]["default_subscription_type"] = "stream"
        assert domain.has_outbox is True

    @pytest.mark.no_test_domain
    def test_returns_true_when_enable_outbox_is_true_with_stream(self):
        """``enable_outbox=True`` with ``stream`` is redundant, and stays valid for backward compatibility."""
        domain = Domain(name="Test")
        domain.config["enable_outbox"] = True
        domain.config["server"]["default_subscription_type"] = "stream"
        assert domain.has_outbox is True

    @pytest.mark.no_test_domain
    def test_returns_false_when_defaults(self):
        domain = Domain(name="Test")
        assert domain.has_outbox is False

    @pytest.mark.no_test_domain
    def test_returns_false_when_event_store_explicit(self):
        domain = Domain(name="Test")
        domain.config["server"]["default_subscription_type"] = "event_store"
        assert domain.has_outbox is False


class TestOutboxSubscriptionValidation:
    @pytest.mark.no_test_domain
    def test_raises_on_outbox_true_with_event_store(self):
        domain = Domain(name="Test")
        domain.config["enable_outbox"] = True
        # The subscription type defaults to "event_store".
        with pytest.raises(ConfigurationError, match="Configuration conflict"):
            domain.init(traverse=False)

    @pytest.mark.no_test_domain
    def test_no_error_when_outbox_true_with_stream(self):
        domain = Domain(name="Test")
        domain.config["enable_outbox"] = True
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.init(traverse=False)

    @pytest.mark.no_test_domain
    def test_no_error_when_stream_without_enable_outbox(self):
        domain = Domain(name="Test")
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.init(traverse=False)

    @pytest.mark.no_test_domain
    def test_no_error_when_defaults(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)


class TestSetupDatabase:
    @pytest.mark.no_test_domain
    def test_setup_database_creates_tables(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        with domain.domain_context():
            domain.setup_database()
            # The memory provider always succeeds, so the test checks only that
            # setup does not raise.
            for provider in domain.databases.values():
                assert provider is not None

    @pytest.mark.no_test_domain
    def test_drop_database_drops_tables(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        with domain.domain_context():
            domain.setup_database()
            domain.drop_database()

    @pytest.mark.no_test_domain
    def test_truncate_database_resets_data(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        with domain.domain_context():
            domain.setup_database()
            domain.truncate_database()
            for provider in domain.databases.values():
                assert provider is not None

    @pytest.mark.no_test_domain
    def test_setup_database_includes_outbox_tables(self):
        domain = Domain(name="Test")
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.init(traverse=False)

        with domain.domain_context():
            domain.setup_database()

            assert "default" in domain._outbox_repos
            outbox_repo = domain._outbox_repos["default"]
            assert outbox_repo._dao is not None


class TestSetupOutbox:
    @pytest.mark.no_test_domain
    def test_setup_outbox_when_enabled(self):
        domain = Domain(name="Test")
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.init(traverse=False)

        with domain.domain_context():
            domain.setup_outbox()

    @pytest.mark.no_test_domain
    def test_setup_outbox_raises_when_not_enabled(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        with domain.domain_context():
            with pytest.raises(ConfigurationError, match="Outbox is not enabled"):
                domain.setup_outbox()

    @pytest.mark.no_test_domain
    def test_setup_outbox_is_idempotent(self):
        domain = Domain(name="Test")
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.init(traverse=False)

        with domain.domain_context():
            domain.setup_outbox()
            domain.setup_outbox()


class TestOutboxInitialization:
    @pytest.mark.no_test_domain
    def test_get_outbox_repo_lazy_initializes(self):
        domain = Domain(name="Test")
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.init(traverse=False)

        # Empty outbox repos make _get_outbox_repo initialize the outbox lazily.
        domain._outbox_repos.clear()

        with domain.domain_context():
            repo = domain._get_outbox_repo("default")
            assert repo is not None

    @pytest.mark.no_test_domain
    def test_initialize_outbox_without_providers(self):
        domain = Domain(name="Test")
        domain.config["server"]["default_subscription_type"] = "stream"
        domain._initialize()

        domain.databases._databases = None

        # With no providers, it logs a debug message and does not raise.
        domain._initialize_outbox()
