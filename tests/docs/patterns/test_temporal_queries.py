"""Each test loads the example fresh and writes an account's history.

``record_account_history`` opens ``acct-1001`` (v0) and verifies it (v1) in the
first save. It raises the limit twice (v2, v3) in the second save. It
suspends the account (v4) in the third.
"""

import pytest

from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain


@pytest.fixture
def example():
    module = load_example("patterns/temporal-queries/001/domain.py")
    with module.compliance.domain_context():
        module.record_account_history()
        yield module
        module.compliance.event_store._adapter.clear()


@pytest.fixture
def repo(example):
    return example.compliance.repository_for(example.Account)


def test_current_state_is_the_last_event(repo):
    account = repo.get("acct-1001")

    assert account._version == 4
    assert account.status == "suspended"
    assert account.verification_status.value == "suspended"
    assert account.suspension_reason == "Suspicious activity"
    assert account.daily_transaction_limit == 100_000.00
    assert account._is_temporal is False


def test_restore_adds_a_new_event_with_the_old_limit(example, repo):
    example.restore_transaction_limit("acct-1001", version=1)

    account = repo.get("acct-1001")
    assert account._version == 5
    assert account.daily_transaction_limit == 1000.00
    # History is kept: version 3 still shows the raised limit.
    assert repo.get("acct-1001", at_version=3).daily_transaction_limit == 100_000.00


def test_restore_to_the_current_limit_changes_nothing_visible(example, repo):
    example.restore_transaction_limit("acct-1001", version=4)

    account = repo.get("acct-1001")
    assert account._version == 5
    assert account.daily_transaction_limit == 100_000.00
