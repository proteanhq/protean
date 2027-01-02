from unittest.mock import patch

import pytest

from protean.domain import Domain
from tests.shared import provider_adapter


class TestProviderManagedFlag:
    @pytest.mark.no_test_domain
    def test_managed_defaults_to_true(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        with domain.domain_context():
            provider = domain.databases["default"]
            assert provider._managed is True

    @pytest.mark.no_test_domain
    def test_managed_false_from_config(self):
        domain = Domain(name="Test")
        domain.config["databases"]["unmanaged"] = {
            "provider": "memory",
            "managed": False,
        }
        domain.init(traverse=False)

        with domain.domain_context():
            assert domain.databases["default"]._managed is True
            assert domain.databases["unmanaged"]._managed is False

    @pytest.mark.no_test_domain
    def test_managed_true_explicit(self):
        domain = Domain(name="Test")
        domain.config["databases"]["explicit"] = {
            "provider": "memory",
            "managed": True,
        }
        domain.init(traverse=False)

        with domain.domain_context():
            assert domain.databases["explicit"]._managed is True


class TestSetupDatabaseSkipsUnmanaged:
    @pytest.mark.no_test_domain
    def test_setup_database_skips_unmanaged_provider(self):
        domain = Domain(name="Test")
        domain.config["databases"]["unmanaged"] = {
            "provider": "memory",
            "managed": False,
        }
        domain.init(traverse=False)

        with domain.domain_context():
            unmanaged = provider_adapter(domain, "unmanaged")
            with patch.object(unmanaged, "create_schema") as mock_create:
                domain.setup_database()
                mock_create.assert_not_called()

    @pytest.mark.no_test_domain
    def test_setup_database_calls_managed_provider(self):
        domain = Domain(name="Test")
        domain.config["databases"]["secondary"] = {
            "provider": "memory",
            "managed": True,
        }
        domain.init(traverse=False)

        with domain.domain_context():
            managed = provider_adapter(domain, "secondary")
            with patch.object(managed, "create_schema") as mock_create:
                domain.setup_database()
                mock_create.assert_called_once()


class TestDropDatabaseSkipsUnmanaged:
    @pytest.mark.no_test_domain
    def test_drop_database_skips_unmanaged_provider(self):
        domain = Domain(name="Test")
        domain.config["databases"]["unmanaged"] = {
            "provider": "memory",
            "managed": False,
        }
        domain.init(traverse=False)

        with domain.domain_context():
            unmanaged = provider_adapter(domain, "unmanaged")
            with patch.object(unmanaged, "drop_schema") as mock_drop:
                domain.drop_database()
                mock_drop.assert_not_called()

    @pytest.mark.no_test_domain
    def test_drop_database_calls_managed_provider(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        with domain.domain_context():
            managed = provider_adapter(domain, "default")
            with patch.object(managed, "drop_schema") as mock_drop:
                domain.drop_database()
                mock_drop.assert_called_once()


class TestTruncateDatabaseSkipsUnmanaged:
    @pytest.mark.no_test_domain
    def test_truncate_database_skips_unmanaged_provider(self):
        domain = Domain(name="Test")
        domain.config["databases"]["unmanaged"] = {
            "provider": "memory",
            "managed": False,
        }
        domain.init(traverse=False)

        with domain.domain_context():
            unmanaged = provider_adapter(domain, "unmanaged")
            with patch.object(unmanaged, "clear") as mock_reset:
                # The test patches create_schema too, so truncation has no side effects.
                with patch.object(unmanaged, "create_schema") as mock_create:
                    domain.truncate_database()
                    mock_reset.assert_not_called()
                    mock_create.assert_not_called()

    @pytest.mark.no_test_domain
    def test_truncate_database_calls_managed_provider(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        with domain.domain_context():
            managed = domain.databases["default"]
            with patch.object(managed, "clear") as mock_reset:
                domain.truncate_database()
                mock_reset.assert_called_once()


class TestOutboxInitializationSkipsUnmanaged:
    @pytest.mark.no_test_domain
    def test_outbox_not_created_for_unmanaged_provider(self):
        domain = Domain(name="Test")
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.config["outbox"]["enabled"] = True
        domain.config["databases"]["unmanaged"] = {
            "provider": "memory",
            "managed": False,
        }
        domain.init(traverse=False)

        with domain.domain_context():
            assert "default" in domain._outbox_repos
            assert "unmanaged" not in domain._outbox_repos

    @pytest.mark.no_test_domain
    def test_outbox_created_for_managed_provider(self):
        domain = Domain(name="Test")
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.config["outbox"]["enabled"] = True
        domain.config["databases"]["secondary"] = {
            "provider": "memory",
            "managed": True,
        }
        domain.init(traverse=False)

        with domain.domain_context():
            assert "default" in domain._outbox_repos
            assert "secondary" in domain._outbox_repos


class TestSetupDatabaseWithOutboxSkipsUnmanaged:
    @pytest.mark.no_test_domain
    def test_setup_database_skips_unmanaged_provider(self):
        domain = Domain(name="Test")
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.config["outbox"]["enabled"] = True
        domain.config["databases"]["unmanaged"] = {
            "provider": "memory",
            "managed": False,
        }
        domain.init(traverse=False)

        with domain.domain_context():
            managed = provider_adapter(domain, "default")
            unmanaged = provider_adapter(domain, "unmanaged")
            with (
                patch.object(managed, "create_schema") as mock_managed_create,
                patch.object(unmanaged, "create_schema") as mock_unmanaged_create,
            ):
                domain.setup_database()

                mock_managed_create.assert_called_once()
                mock_unmanaged_create.assert_not_called()


class TestMixedManagedUnmanaged:
    @pytest.mark.no_test_domain
    def test_only_managed_providers_in_full_lifecycle(self):
        domain = Domain(name="Test")
        domain.config["databases"]["managed_extra"] = {
            "provider": "memory",
            "managed": True,
        }
        domain.config["databases"]["unmanaged_extra"] = {
            "provider": "memory",
            "managed": False,
        }
        domain.init(traverse=False)

        with domain.domain_context():
            unmanaged = provider_adapter(domain, "unmanaged_extra")

            with (
                patch.object(unmanaged, "create_schema") as mock_create,
                patch.object(unmanaged, "clear") as mock_reset,
                patch.object(unmanaged, "drop_schema") as mock_drop,
            ):
                domain.setup_database()
                domain.truncate_database()
                domain.drop_database()

                mock_create.assert_not_called()
                mock_reset.assert_not_called()
                mock_drop.assert_not_called()
