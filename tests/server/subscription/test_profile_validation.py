import pytest

from protean.exceptions import ConfigurationError
from protean.server.subscription.config_resolver import ConfigResolver


class TestProfileValidation:
    @pytest.mark.parametrize(
        "profile", ["nonexistent_profile", 12345], ids=["unknown_name", "non_string"]
    )
    def test_profile_defaults_unknown_profile_raises(self, test_domain, profile):
        # The resolver never falls back to a default profile. It turns a non-string
        # value into a string, which matches no profile.
        resolver = ConfigResolver(test_domain)

        with pytest.raises(ConfigurationError, match="Unknown subscription profile"):
            resolver._profile_defaults(profile)
