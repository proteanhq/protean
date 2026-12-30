"""The ``--db``, ``--store`` and ``--broker`` pytest flags select real adapters.

The tests use in-memory adapters by default. The flags are the ones the rest of
the test suite uses. Each test loads a chapter from ``docs_src`` and runs the
same logic as the chapter's ``if __name__ == "__main__"`` block.
"""

import os
import runpy
import shutil
import subprocess
import sys
import tomllib
import types
from datetime import UTC, datetime
from pathlib import Path

import pytest

from protean import Domain
from protean.exceptions import ObjectNotFoundError, ValidationError
from tests.docs.support import (
    DOCS,
    DOCS_SRC,
    added_example_modules,
    close_examples,
    domain_from_config,
    fail_repository_loads,
    latest_fact_event,
    load_example,
    outcome_counts,
    run_example_tests,
)
from tests.shared import provider_adapter

# ``load_example`` runs a chapter afresh on every call, so the module loads each
# chapter once. Each chapter has its own Domain instance.
_BEFORE_CHAPTERS = set(sys.modules)
ch01 = load_example("guides/getting-started/es-tutorial/ch01/domain.py")
ch02 = load_example("guides/getting-started/es-tutorial/ch02/domain.py")
ch03 = load_example("guides/getting-started/es-tutorial/ch03/domain.py")
ch04 = load_example("guides/getting-started/es-tutorial/ch04/domain.py")
ch05 = load_example("guides/getting-started/es-tutorial/ch05/domain.py")
ch06 = load_example("guides/getting-started/es-tutorial/ch06/domain.py")
ch07 = load_example("guides/getting-started/es-tutorial/ch07/domain.py")
ch08 = load_example("guides/getting-started/es-tutorial/ch08/domain.py")
# Chapter 8 initialises its domain in the demo block, after domain.toml has set
# the adapters.
ch08.domain.init()
ch09 = load_example("guides/getting-started/es-tutorial/ch09/domain.py")
ch10 = load_example("guides/getting-started/es-tutorial/ch10/domain.py")
ch11 = load_example("guides/getting-started/es-tutorial/ch11/domain.py")
ch11_v3 = load_example("guides/getting-started/es-tutorial/ch11_v3/domain.py")
ch12 = load_example("guides/getting-started/es-tutorial/ch12/domain.py")
ch13 = load_example("guides/getting-started/es-tutorial/ch13/domain.py")
ch14 = load_example("guides/getting-started/es-tutorial/ch14/domain.py")
ch15 = load_example("guides/getting-started/es-tutorial/ch15/domain.py")
ch16 = load_example("guides/getting-started/es-tutorial/ch16/domain.py")
ch17 = load_example("guides/getting-started/es-tutorial/ch17/domain.py")
ch18 = load_example("guides/getting-started/es-tutorial/ch18/domain.py")
ch19 = load_example("guides/getting-started/es-tutorial/ch19/domain.py")
ch20 = load_example("guides/getting-started/es-tutorial/ch20/domain.py")
ch21 = load_example("guides/getting-started/es-tutorial/ch21/domain.py")
ch22 = load_example("guides/getting-started/es-tutorial/ch22/domain.py")

# pytest imports this file once, so the chapters above load once and the
# per-test fixture never closes them. This fixture closes them after the last
# test in the file.
_CHAPTERS = added_example_modules(_BEFORE_CHAPTERS)


@pytest.fixture(scope="module", autouse=True)
def _close_chapters():
    yield
    close_examples(_CHAPTERS)


# These chapters have projections. On a real database, the tests create and drop
# their artifacts.
_HAS_PROJECTIONS = {ch06, ch08, ch15, ch18, ch20, ch22}


def _cleanup(domain) -> None:
    for provider_name in domain.databases:
        provider = provider_adapter(domain, provider_name)
        try:
            provider.clear()
        finally:
            provider.close()

    if domain.event_store._adapter:
        try:
            domain.event_store._adapter.clear()
        finally:
            domain.event_store._adapter.close()


def _configure_domain(
    domain, db_config: dict, store_config: dict, broker_config: dict
) -> None:
    """Reconfigure a chapter domain the way ``test_domain`` in ``conftest.py`` does.

    ``_initialize()`` reconnects the adapters after the config keys change.
    """
    domain.config["databases"]["default"] = db_config
    domain.config["event_store"] = store_config
    domain.config["brokers"]["default"] = broker_config
    domain.config["command_processing"] = "sync"
    domain.config["event_processing"] = "sync"
    domain.config["message_processing"] = "sync"
    domain._initialize()


class _ESTutorialBase:
    """Reconfigure each test's chapter domain with the session adapter configs.

    The autouse fixture applies ``db_config``, ``store_config`` and
    ``broker_config`` from ``conftest.py``, the configs the ``test_domain``
    fixture uses.
    """

    _chapter_mod: types.ModuleType  # set by each subclass

    @pytest.fixture(autouse=True)
    def _configure_chapter(self, db_config, store_config, broker_config):
        mod = self._chapter_mod
        domain = mod.domain
        _configure_domain(domain, db_config, store_config, broker_config)

        has_projections = mod in _HAS_PROJECTIONS
        if has_projections:
            provider_adapter(domain, "default").create_schema()

        yield domain

        if has_projections:
            provider_adapter(domain, "default").drop_schema()

        _cleanup(domain)


@pytest.mark.no_test_domain
class TestESTutorialCh01(_ESTutorialBase):
    _chapter_mod = ch01

    def test_faithful_ledger(self):
        domain = ch01.domain
        with domain.domain_context():
            account = ch01.Account.open("ACC-001", "Alice Johnson", 1000.00)
            repo = domain.repository_for(ch01.Account)
            repo.add(account)

            loaded = repo.get(account.account_id)
            assert loaded.holder_name == "Alice Johnson"
            assert loaded.balance == 1000.00
            assert loaded.status == "ACTIVE"


@pytest.mark.no_test_domain
class TestESTutorialCh02(_ESTutorialBase):
    _chapter_mod = ch02

    def test_deposits_and_withdrawals(self):
        domain = ch02.domain
        with domain.domain_context():
            account = ch02.Account.open("ACC-001", "Alice Johnson", 1000.00)
            account.deposit(500.00, reference="paycheck")
            account.deposit(200.00, reference="refund")
            account.withdraw(150.00, reference="groceries")

            repo = domain.repository_for(ch02.Account)
            repo.add(account)

            loaded = repo.get(account.account_id)
            assert loaded.balance == 1550.00
            assert loaded._version == 3

            with pytest.raises(ValidationError):
                loaded.withdraw(10000.00)


@pytest.mark.no_test_domain
class TestESTutorialCh03(_ESTutorialBase):
    _chapter_mod = ch03

    def test_commands_and_pipeline(self):
        domain = ch03.domain
        with domain.domain_context():
            account_id = domain.process(
                ch03.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=1000.00,
                )
            )
            domain.process(
                ch03.MakeDeposit(
                    account_id=account_id, amount=500.00, reference="paycheck"
                )
            )
            domain.process(
                ch03.MakeWithdrawal(
                    account_id=account_id, amount=150.00, reference="groceries"
                )
            )

            account = domain.repository_for(ch03.Account).get(account_id)
            assert account.balance == 1350.00


@pytest.mark.no_test_domain
class TestESTutorialCh04(_ESTutorialBase):
    _chapter_mod = ch04

    def test_business_rules(self):
        domain = ch04.domain
        with domain.domain_context():
            account_id = domain.process(
                ch04.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=100.00,
                )
            )

            # A withdrawal above the balance is an overdraft and is rejected.
            with pytest.raises(ValidationError):
                domain.process(
                    ch04.MakeWithdrawal(account_id=account_id, amount=200.00)
                )

            # The account cannot close while its balance is not zero.
            with pytest.raises(ValidationError):
                domain.process(
                    ch04.CloseAccount(account_id=account_id, reason="Customer request")
                )

            # The account closes once the holder withdraws the whole balance.
            domain.process(ch04.MakeWithdrawal(account_id=account_id, amount=100.00))
            domain.process(
                ch04.CloseAccount(account_id=account_id, reason="Customer request")
            )

            account = domain.repository_for(ch04.Account).get(account_id)
            assert account.status == "CLOSED"
            assert account.balance == 0.0


@pytest.mark.no_test_domain
class TestESTutorialCh05(_ESTutorialBase):
    _chapter_mod = ch05

    @pytest.fixture(autouse=True)
    def _reset_event_store_between_tests(self, _configure_chapter):
        """Reset the event store before each test to avoid stream version conflicts.

        Ch05's tests all use the same account_id="acc-123".
        """
        domain = _configure_chapter
        if domain.event_store._adapter:
            domain.event_store._adapter.clear()

    def _make_account_opened(self):
        return ch05.AccountOpened(
            account_id="acc-123",
            account_number="ACC-001",
            holder_name="Alice Johnson",
            opening_deposit=1000.00,
        )

    def test_open_account(self):
        with ch05.domain.domain_context():
            ch05.test_open_account()

    def test_deposit_increases_balance(self):
        with ch05.domain.domain_context():
            ch05.test_deposit_increases_balance(self._make_account_opened())

    def test_overdraft_is_rejected(self):
        with ch05.domain.domain_context():
            ch05.test_overdraft_is_rejected(self._make_account_opened())

    def test_full_account_lifecycle(self):
        with ch05.domain.domain_context():
            ch05.test_full_account_lifecycle(self._make_account_opened())

    def test_cannot_close_with_balance(self):
        funded = [
            self._make_account_opened(),
            ch05.DepositMade(account_id="acc-123", amount=500.00, reference="paycheck"),
            ch05.DepositMade(account_id="acc-123", amount=200.00, reference="refund"),
        ]
        with ch05.domain.domain_context():
            ch05.test_cannot_close_with_balance(funded)


class TestESTutorialCh05UnderPytest:
    """The chapter's own conftest and fixtures drive its tests under pytest."""

    def test_the_chapter_file_passes_under_pytest(self):
        result = run_example_tests("guides/getting-started/es-tutorial/ch05/domain.py")
        assert result.returncode == 0, result.stdout + result.stderr
        assert outcome_counts(result) == {"passed": 5}


@pytest.mark.no_test_domain
class TestESTutorialCh06(_ESTutorialBase):
    _chapter_mod = ch06

    def test_account_dashboard(self):
        domain = ch06.domain
        with domain.domain_context():
            account_id = domain.process(
                ch06.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=1000.00,
                )
            )
            domain.process(
                ch06.MakeDeposit(
                    account_id=account_id, amount=500.00, reference="paycheck"
                )
            )

            summary = domain.repository_for(ch06.AccountSummary).get(account_id)
            assert summary.balance == 1500.00
            assert summary.transaction_count == 2


@pytest.mark.no_test_domain
class TestESTutorialCh07(_ESTutorialBase):
    _chapter_mod = ch07

    def test_reacting_to_events(self):
        domain = ch07.domain
        with domain.domain_context():
            account_id = domain.process(
                ch07.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=500.00,
                )
            )
            domain.process(
                ch07.MakeDeposit(
                    account_id=account_id,
                    amount=15000.00,
                    reference="wire transfer",
                )
            )
            domain.process(
                ch07.MakeWithdrawal(
                    account_id=account_id,
                    amount=6000.00,
                    reference="property payment",
                )
            )

            account = domain.repository_for(ch07.Account).get(account_id)
            assert account.balance == 9500.00


@pytest.mark.no_test_domain
class TestESTutorialCh08(_ESTutorialBase):
    _chapter_mod = ch08

    def test_going_async(self):
        domain = ch08.domain
        with domain.domain_context():
            # The test checks registration and runs every step synchronously, with no async server.
            assert len(domain.registry.aggregates) > 0
            assert len(domain.registry.commands) > 0
            assert len(domain.registry.events) > 0

            account_id = domain.process(
                ch08.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=1000.00,
                )
            )
            domain.process(
                ch08.MakeDeposit(account_id=account_id, amount=500.00, reference="test")
            )

            account = domain.repository_for(ch08.Account).get(account_id)
            assert account.balance == 1500.00

            # Sync processing keeps the projection current.
            summary = domain.repository_for(ch08.AccountSummary).get(account_id)
            assert summary.balance == 1500.00
            assert summary.transaction_count == 2

    def test_async_command_is_stored_and_not_handled(self):
        domain = ch08.domain
        with domain.domain_context():
            domain.config["command_processing"] = "async"
            try:
                position = domain.process(
                    ch08.OpenAccount(
                        account_number="ACC-001",
                        holder_name="Alice Johnson",
                        opening_deposit=1000.00,
                    )
                )
            finally:
                domain.config["command_processing"] = "sync"

            assert position == 0
            category = f"{ch08.Account.meta_.stream_category}:command"
            stored = domain.event_store._adapter.get_category_messages(category)
            assert [message["type"] for message in stored] == ["Fidelis.OpenAccount.v1"]
            assert domain.repository_for(ch08.AccountSummary).query.all().items == []

    def test_command_handler_reads_commands_from_the_event_store(self):
        assert ch08.AccountCommandHandler.meta_.subscription_type == "event_store"
        assert ch08.NotificationHandler.meta_.subscription_type is None


CH08_TOML = "guides/getting-started/es-tutorial/ch08/project/domain.toml"


@pytest.mark.no_test_domain
def test_ch08_domain_toml_configures_the_async_stack(tmp_path, monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("MESSAGE_DB_URL", raising=False)
    raw = tomllib.loads((DOCS_SRC / CH08_TOML).read_text(encoding="utf-8"))
    assert raw["event_processing"] == "async"
    assert raw["command_processing"] == "async"
    assert "enable_outbox" not in raw

    domain = domain_from_config(CH08_TOML, tmp_path)
    assert domain.config["event_processing"] == "async"
    assert domain.config["command_processing"] == "async"
    assert domain.config["brokers"]["default"] == {
        "provider": "redis",
        "URI": "redis://localhost:6379/0",
    }
    assert domain.config["event_store"] == {
        "provider": "message_db",
        "database_uri": "postgresql://message_store@localhost:5433/message_store",
    }
    assert domain.config["databases"]["default"]["provider"] == "sqlite"
    assert domain.has_outbox


CHAPTERS = DOCS_SRC / "guides/getting-started/es-tutorial"

# The chapters whose demo block sets the processing modes that ``domain.toml``
# sets to async from chapter 8 on.
_SYNC_DEMO_CHAPTERS = [
    "ch09",
    "ch10",
    "ch11",
    "ch12",
    "ch13",
    "ch14",
    "ch15",
    "ch16",
    "ch20",
    "ch22",
]


def _run_script(chapter: str, folder: Path) -> subprocess.CompletedProcess[str]:
    """Run the chapter's Full Source as ``python fidelis.py`` in ``folder``."""
    shutil.copy(CHAPTERS / chapter / "domain.py", folder / "fidelis.py")
    # A loaded test machine can push a handler past the slow-handler
    # threshold, and the warning it logs would land in stderr.
    (folder / "domain.toml").write_text(
        'event_processing = "async"\ncommand_processing = "async"\n'
        "[logging]\nslow_handler_threshold_ms = 0\n"
    )
    # Both variables override the logging configuration of the script.
    env = {
        name: value
        for name, value in os.environ.items()
        if name not in {"PROTEAN_ENV", "PROTEAN_LOG_LEVEL"}
    }
    return subprocess.run(
        [sys.executable, "fidelis.py"],
        check=False,
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.no_test_domain
@pytest.mark.parametrize("chapter", _SYNC_DEMO_CHAPTERS)
def test_import_keeps_the_settings_from_domain_toml(chapter, tmp_path):
    shutil.copy(CHAPTERS / chapter / "domain.py", tmp_path / "fidelis.py")
    (tmp_path / "domain.toml").write_text(
        'event_processing = "async"\ncommand_processing = "async"\n'
        "snapshot_threshold = 50\n"
    )

    fidelis = load_example("fidelis.py", root=tmp_path)

    assert fidelis.domain.config["event_processing"] == "async"
    assert fidelis.domain.config["command_processing"] == "async"
    assert fidelis.domain.config["snapshot_threshold"] == 50


@pytest.mark.no_test_domain
@pytest.mark.parametrize("chapter", _SYNC_DEMO_CHAPTERS)
def test_script_runs_its_demo_without_a_server(chapter, tmp_path):
    run = _run_script(chapter, tmp_path)

    assert run.returncode == 0, run.stderr
    assert run.stderr == ""
    assert run.stdout.splitlines()[-1] == "All checks passed!"


@pytest.mark.no_test_domain
def test_ch12_demo_writes_an_automatic_snapshot(tmp_path):
    script = tmp_path / "fidelis.py"
    shutil.copy(CHAPTERS / "ch12" / "domain.py", script)
    (tmp_path / "domain.toml").write_text("snapshot_threshold = 50\n")

    demo = runpy.run_path(str(script), run_name="__main__")
    domain = demo["domain"]
    try:
        category = demo["Account"].meta_.stream_category
        snapshots = domain.event_store._adapter.get_stream_messages(
            f"{category}:snapshot-{demo['account_id']}"
        )
    finally:
        domain.close()

    # The fifth deposit's load writes the first snapshot, and
    # ``create_snapshot()`` writes the second.
    assert [row["data"]["balance"] for row in snapshots] == [1400.00, 1700.00]


def _event_types(domain: Domain) -> list[str]:
    return [
        message.metadata.headers.type for message in domain.event_store.read("$all")
    ]


@pytest.mark.no_test_domain
class TestESTutorialCh09(_ESTutorialBase):
    _chapter_mod = ch09

    @staticmethod
    def _open(domain, number: str, holder: str, deposit: float) -> str:
        return domain.process(
            ch09.OpenAccount(
                account_number=number, holder_name=holder, opening_deposit=deposit
            )
        )

    @staticmethod
    def _transfer(domain, source_id: str, destination_id: str, amount: float):
        transfer_id = domain.process(
            ch09.InitiateTransfer(
                source_account_id=source_id,
                destination_account_id=destination_id,
                amount=amount,
            )
        )
        return domain.repository_for(ch09.Transfer).get(transfer_id)

    def test_transfer_moves_funds_and_completes(self):
        domain = ch09.domain
        with domain.domain_context():
            alice_id = self._open(domain, "ACC-001", "Alice Johnson", 10000.00)
            bob_id = self._open(domain, "ACC-002", "Bob Smith", 5000.00)

            transfer = self._transfer(domain, alice_id, bob_id, 3000.00)

            accounts = domain.repository_for(ch09.Account)
            assert transfer.status == "COMPLETED"
            assert accounts.get(alice_id).balance == 7000.00
            assert accounts.get(bob_id).balance == 8000.00

    def test_declined_deposit_reverses_the_withdrawal(self):
        domain = ch09.domain
        with domain.domain_context():
            alice_id = self._open(domain, "ACC-001", "Alice Johnson", 10000.00)
            carol_id = self._open(domain, "ACC-003", "Carol Davis", 0.00)
            domain.process(ch09.CloseAccount(account_id=carol_id))

            transfer = self._transfer(domain, alice_id, carol_id, 500.00)

            assert transfer.status == "FAILED"
            assert domain.repository_for(ch09.Account).get(alice_id).balance == 10000.00
            stream = f"{ch09.Account.meta_.stream_category}-{alice_id}"
            alice_events = [
                (
                    message["type"],
                    message["data"]["amount"],
                    message["data"]["reference"],
                )
                for message in domain.event_store._adapter.get_stream_messages(stream)
                if message["type"] != "Fidelis.AccountOpened.v1"
            ]
            assert alice_events == [
                (
                    "Fidelis.WithdrawalMade.v1",
                    500.00,
                    f"transfer:{transfer.transfer_id}",
                ),
                ("Fidelis.DepositMade.v1", 500.00, f"reversal:{transfer.transfer_id}"),
            ]

    def test_declined_withdrawal_fails_the_transfer(self):
        domain = ch09.domain
        with domain.domain_context():
            alice_id = self._open(domain, "ACC-001", "Alice Johnson", 100.00)
            bob_id = self._open(domain, "ACC-002", "Bob Smith", 5000.00)

            transfer = self._transfer(domain, alice_id, bob_id, 500.00)

            accounts = domain.repository_for(ch09.Account)
            assert transfer.status == "FAILED"
            assert accounts.get(alice_id).balance == 100.00
            assert accounts.get(bob_id).balance == 5000.00

    def test_transfer_of_a_non_positive_amount_is_rejected(self):
        domain = ch09.domain
        with domain.domain_context():
            alice_id = self._open(domain, "ACC-001", "Alice Johnson", 100.00)
            bob_id = self._open(domain, "ACC-002", "Bob Smith", 100.00)

            with pytest.raises(ValidationError, match="must be positive"):
                self._transfer(domain, alice_id, bob_id, 0.00)

    @pytest.mark.parametrize("missing", ["source", "destination"])
    def test_transfer_naming_a_missing_account_is_rejected(self, missing):
        domain = ch09.domain
        with domain.domain_context():
            account_id = self._open(domain, "ACC-001", "Alice Johnson", 10000.00)
            ids = {"source": account_id, "destination": account_id}
            ids[missing] = "no-such-account"

            with pytest.raises(ObjectNotFoundError, match="no-such-account"):
                self._transfer(domain, ids["source"], ids["destination"], 500.00)

            account = domain.repository_for(ch09.Account).get(account_id)
            assert account.balance == 10000.00
            event_types = _event_types(domain)
            assert "Fidelis.TransferInitiated.v1" not in event_types
            assert "Fidelis.WithdrawalMade.v1" not in event_types

    def test_script_prints_the_page_output(self, tmp_path):
        run = _run_script("ch09", tmp_path)
        assert run.returncode == 0, run.stderr
        assert run.stderr == ""

        page = (DOCS / "tutorials/fidelis/09-transferring-funds.md").read_text(
            encoding="utf-8"
        )
        block = page.split("$ python fidelis.py\n", 1)[1].split("```", 1)[0]
        assert run.stdout == block

    def test_direct_deposit_into_a_closed_account_is_rejected(self):
        domain = ch09.domain
        with domain.domain_context():
            carol_id = self._open(domain, "ACC-003", "Carol Davis", 0.00)
            domain.process(ch09.CloseAccount(account_id=carol_id))

            with pytest.raises(ValidationError, match="Account is closed"):
                domain.process(ch09.MakeDeposit(account_id=carol_id, amount=50.00))


@pytest.mark.no_test_domain
class TestESTutorialCh10(_ESTutorialBase):
    _chapter_mod = ch10

    def test_entities_inside_aggregates(self):
        domain = ch10.domain
        with domain.domain_context():
            account_id = domain.process(
                ch10.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=5000.00,
                )
            )
            domain.process(
                ch10.AddSignatory(
                    account_id=account_id,
                    name="Bob Smith",
                    email="bob@fidelis.com",
                    role="MANAGER",
                )
            )
            domain.process(
                ch10.AddSignatory(
                    account_id=account_id,
                    name="Carol Davis",
                    email="carol@fidelis.com",
                    role="OPERATOR",
                )
            )

            account = domain.repository_for(ch10.Account).get(account_id)
            assert len(account.signatories) == 2
            assert account.signatories[0].name == "Bob Smith"

            domain.process(
                ch10.RemoveSignatory(account_id=account_id, email="bob@fidelis.com")
            )

            account = domain.repository_for(ch10.Account).get(account_id)
            assert len(account.signatories) == 1
            assert account.signatories[0].name == "Carol Davis"


@pytest.mark.no_test_domain
class TestESTutorialCh11(_ESTutorialBase):
    _chapter_mod = ch11

    def test_event_upcasting(self):
        domain = ch11.domain
        with domain.domain_context():
            account_id = domain.process(
                ch11.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=1000.00,
                )
            )
            domain.process(
                ch11.MakeDeposit(
                    account_id=account_id,
                    amount=500.00,
                    reference="paycheck",
                    source_type="payroll",
                )
            )
            domain.process(
                ch11.MakeDeposit(
                    account_id=account_id,
                    amount=250.00,
                    reference="wire-transfer",
                    source_type="bank_transfer",
                )
            )

            account = domain.repository_for(ch11.Account).get(account_id)
            assert account.balance == 1750.00

            assert ch11.UpcastDepositV1ToV2.meta_.event_type == ch11.DepositMade
            assert ch11.UpcastDepositV1ToV2.meta_.from_version == 1
            assert ch11.UpcastDepositV1ToV2.meta_.to_version == 2


def _write_old_deposit(domain, account_id: str, version: int, data: dict) -> None:
    """Append a ``DepositMade`` payload stored at an older schema version."""
    event_cls = ch11_v3.DepositMade
    type_string = event_cls.__type__.rsplit(".", 1)[0] + f".v{version}"
    category = ch11_v3.Account.meta_.stream_category
    stream = f"{category}-{account_id}"
    store = domain.event_store._adapter
    position = len(store.get_stream_messages(stream))
    store.write_message(
        stream,
        type_string,
        {"account_id": account_id, **data},
        {
            "headers": {
                "id": f"{account_id}-{position}",
                "type": type_string,
                "time": "2025-01-01T00:00:00+00:00",
                "stream": stream,
            },
            "envelope": {"specversion": "1.0"},
            "domain": {
                "fqn": f"{event_cls.__module__}.{event_cls.__qualname__}",
                "kind": "EVENT",
                "origin_stream": None,
                "stream_category": category,
                "version": version,
                "sequence_id": str(position),
                "asynchronous": True,
            },
        },
        position - 1,
    )


@pytest.mark.no_test_domain
class TestESTutorialCh11ChainedUpcasters(_ESTutorialBase):
    _chapter_mod = ch11_v3

    def _open_account(self, domain) -> str:
        account = ch11_v3.Account.open(holder_name="Alice", opening_deposit=1000.00)
        domain.repository_for(ch11_v3.Account).add(account)
        return str(account.account_id)

    def test_v1_deposit_passes_through_both_upcasters(self):
        domain = ch11_v3.domain
        with domain.domain_context():
            account_id = self._open_account(domain)
            _write_old_deposit(domain, account_id, 1, {"amount": 50.0})

            account = domain.repository_for(ch11_v3.Account).get(account_id)
            assert account.balance == 1050.00
            assert account.last_source_type == "unknown"
            assert account.currency == "USD"

    def test_each_upcaster_adds_its_field(self):
        assert ch11_v3.UpcastDepositV1ToV2().upcast({"amount": 50.0}) == {
            "amount": 50.0,
            "source_type": "unknown",
        }
        assert ch11_v3.UpcastDepositV2ToV3().upcast(
            {"amount": 50.0, "source_type": "payroll"}
        ) == {"amount": 50.0, "source_type": "payroll", "currency": "USD"}

    def test_a_v1_payload_runs_through_both_upcasters_in_order(self):
        base_type = ch11_v3.DepositMade.__type__.rsplit(".", 1)[0]

        upcast = ch11_v3.domain._upcaster_chain.upcast(base_type, 1, {"amount": 50.0})

        assert upcast == {"amount": 50.0, "source_type": "unknown", "currency": "USD"}

    def test_v2_deposit_keeps_its_source_and_gains_currency(self):
        domain = ch11_v3.domain
        with domain.domain_context():
            account_id = self._open_account(domain)
            _write_old_deposit(
                domain, account_id, 2, {"amount": 75.0, "source_type": "payroll"}
            )

            account = domain.repository_for(ch11_v3.Account).get(account_id)
            assert account.balance == 1075.00
            assert account.last_source_type == "payroll"
            assert account.currency == "USD"

    def test_current_deposit_keeps_its_currency(self):
        domain = ch11_v3.domain
        with domain.domain_context():
            repo = domain.repository_for(ch11_v3.Account)
            account = ch11_v3.Account.open(holder_name="Bob", opening_deposit=10.00)
            account.deposit(5.00, source_type="cash", currency="EUR")
            repo.add(account)

            account = repo.get(account.account_id)
            assert account.balance == 15.00
            assert account.currency == "EUR"
            assert account.last_source_type == "cash"


@pytest.mark.no_test_domain
class TestESTutorialCh12(_ESTutorialBase):
    _chapter_mod = ch12

    def test_snapshots(self):
        domain = ch12.domain
        with domain.domain_context():
            account_id = domain.process(
                ch12.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=1000.00,
                )
            )
            for i in range(1, 8):
                domain.process(
                    ch12.MakeDeposit(
                        account_id=account_id,
                        amount=100.00,
                        reference=f"deposit-{i}",
                    )
                )

            created = domain.create_snapshot(ch12.Account, account_id)
            assert created is True

            account = domain.repository_for(ch12.Account).get(account_id)
            assert account.balance == 1700.00  # 1000 + (7 * 100)

    def test_snapshots_on_demand(self):
        domain = ch12.domain
        with domain.domain_context():
            account_ids = [
                domain.process(
                    ch12.OpenAccount(
                        account_number=f"ACC-00{n}",
                        holder_name="Alice Johnson",
                        opening_deposit=1000.00,
                    )
                )
                for n in (1, 2)
            ]
            for account_id in account_ids:
                domain.process(ch12.MakeDeposit(account_id=account_id, amount=100.00))

        assert ch12.snapshot_accounts(account_ids[0]) == (True, 2)

        with domain.domain_context():
            account = domain.repository_for(ch12.Account).get(account_ids[0])
            assert account.balance == 1100.00

    def test_snapshot_of_a_missing_account_fails(self):
        with pytest.raises(ObjectNotFoundError):
            ch12.snapshot_accounts("no-such-account")


@pytest.mark.no_test_domain
class TestESTutorialCh13(_ESTutorialBase):
    _chapter_mod = ch13

    def test_temporal_queries(self, capsys):
        domain = ch13.domain
        with domain.domain_context():
            account_id = domain.process(
                ch13.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=1000.00,
                )
            )
            domain.process(
                ch13.MakeDeposit(
                    account_id=account_id, amount=500.00, reference="paycheck"
                )
            )
            domain.process(
                ch13.MakeDeposit(
                    account_id=account_id, amount=200.00, reference="refund"
                )
            )

            midpoint = datetime.now(UTC)

            domain.process(
                ch13.MakeWithdrawal(
                    account_id=account_id, amount=500.00, reference="rent"
                )
            )
            domain.process(
                ch13.MakeDeposit(
                    account_id=account_id, amount=300.00, reference="freelance"
                )
            )

            repo = domain.repository_for(ch13.Account)

            current = repo.get(account_id)
            assert current.balance == 1500.00

            # at_version=2 replays events 0, 1, 2 (first 3 events)
            historical = ch13.account_at_version(account_id, 2)
            assert historical.balance == 1700.00

            # The midpoint falls before the rent withdrawal.
            snapshot_in_time = ch13.account_as_of(account_id, midpoint)
            assert snapshot_in_time.balance == 1700.00

            # Temporal aggregates are read-only, and the guard leaves no event
            message = ch13.try_to_change(historical)
            assert message.startswith("Cannot raise events on a temporally-loaded")
            assert historical._events == []

            # The current aggregate is not temporal, so it can change
            assert ch13.try_to_change(current) == ""

        printed = capsys.readouterr().out.splitlines()
        assert "Balance at version 2: $1700.00" in printed
        assert f"Balance on {midpoint:%B %d}: $1700.00" in printed
        assert message in printed


@pytest.mark.no_test_domain
class TestESTutorialCh14(_ESTutorialBase):
    _chapter_mod = ch14

    def test_connecting_outside_world(self):
        domain = ch14.domain
        with domain.domain_context():
            account_id = domain.process(
                ch14.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=1000.00,
                )
            )

            # The test calls the subscriber directly in place of a broker delivery.
            webhook_payload = {
                "id": "pf-txn-42",
                "type": "payment.completed",
                "account_id": account_id,
                "amount": 250.00,
                "reference": "payflow-pf-txn-42",
            }
            subscriber = ch14.PayFlowWebhookSubscriber()
            subscriber(webhook_payload)

            account = domain.repository_for(ch14.Account).get(account_id)
            assert account.balance == 1250.00

            assert ch14.add_tenant_context in domain._event_enrichers
            assert ch14.add_request_context in domain._command_enrichers

    def test_audit_handler_reads_the_tenant_from_the_event(self, capsys):
        domain = ch14.domain
        with domain.domain_context():
            account_id = domain.process(
                ch14.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=1000.00,
                )
            )
            domain.process(ch14.MakeDeposit(account_id=account_id, amount=10.00))

        printed = capsys.readouterr().out.splitlines()
        assert printed.count("[Audit] Deposit for tenant fidelis-main") == 1

    def test_handle_error_reports_the_failure(self, capsys):
        ch14.PayFlowWebhookSubscriber.handle_error(
            KeyError("account_id"), {"type": "payment.completed"}
        )

        assert capsys.readouterr().out == (
            "[PayFlow] Error processing webhook: 'account_id' | "
            "Payload: {'type': 'payment.completed'}\n"
        )


@pytest.mark.no_test_domain
class TestESTutorialCh15(_ESTutorialBase):
    _chapter_mod = ch15

    def test_fact_events(self):
        domain = ch15.domain
        with domain.domain_context():
            account_id = domain.process(
                ch15.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=1000.00,
                )
            )
            domain.process(
                ch15.MakeDeposit(
                    account_id=account_id, amount=500.00, reference="paycheck"
                )
            )
            domain.process(
                ch15.MakeWithdrawal(
                    account_id=account_id, amount=200.00, reference="groceries"
                )
            )

            account = domain.repository_for(ch15.Account).get(account_id)
            assert account.balance == 1300.00

            fact_stream = f"{ch15.Account.meta_.stream_category}-fact-{account_id}"
            fact_messages = domain.event_store.read(fact_stream)
            assert len(fact_messages) == 3

            last_fact = fact_messages[-1].to_domain_object()
            assert last_fact.balance == 1300.00
            assert last_fact.status == "ACTIVE"

    def test_report_follows_the_account(self):
        domain = ch15.domain
        with domain.domain_context():
            account_id = domain.process(
                ch15.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=1000.00,
                )
            )
            handler = ch15.AccountReportHandler()
            handler.on_account_fact_event(
                latest_fact_event(domain, ch15.Account, account_id)
            )
            reports = domain.repository_for(ch15.AccountReport)
            assert reports.get(account_id).balance == 1000.00

            domain.process(
                ch15.MakeDeposit(account_id=account_id, amount=500.00, reference="pay")
            )
            handler.on_account_fact_event(
                latest_fact_event(domain, ch15.Account, account_id)
            )

            report = reports.get(account_id)
            assert (
                report.account_number,
                report.holder_name,
                report.balance,
                report.status,
            ) == ("ACC-001", "Alice Johnson", 1500.00, "ACTIVE")

    def test_report_handler_lets_a_load_failure_propagate(self, monkeypatch):
        domain = ch15.domain
        with domain.domain_context():
            account_id = domain.process(
                ch15.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=1000.00,
                )
            )
            fact = latest_fact_event(domain, ch15.Account, account_id)
            handler = ch15.AccountReportHandler()
            handler.on_account_fact_event(fact)
            fail_repository_loads(
                monkeypatch, domain.repository_for(ch15.AccountReport)
            )

            with pytest.raises(ConnectionError, match="database unavailable"):
                handler.on_account_fact_event(fact)


@pytest.mark.no_test_domain
class TestESTutorialCh16(_ESTutorialBase):
    _chapter_mod = ch16

    def test_message_tracing(self):
        domain = ch16.domain
        with domain.domain_context():
            account_id = domain.process(
                ch16.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=5000.00,
                ),
                correlation_id="audit-trail-dep-9921",
            )
            domain.process(
                ch16.MakeDeposit(
                    account_id=account_id,
                    amount=15000.00,
                    reference="wire-transfer-001",
                ),
                correlation_id="audit-trail-dep-9921",
            )

            tree = domain.event_store.build_causation_tree("audit-trail-dep-9921")
            assert tree is not None

            account = domain.repository_for(ch16.Account).get(account_id)
            assert account.balance == 20000.00

    def test_correlated_deposit_and_tracing(self):
        domain = ch16.domain
        with domain.domain_context():
            account_id = domain.process(
                ch16.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=5000.00,
                ),
                correlation_id="audit-trail-dep-9921",
            )
            ch16.make_large_deposit(account_id)

            account = domain.repository_for(ch16.Account).get(account_id)
            assert account.balance == 20000.00

            category = ch16.Account.meta_.stream_category
            deposits = [
                message
                for message in domain.event_store.read(f"{category}-{account_id}")
                if message.metadata.headers.type.endswith(".DepositMade.v1")
            ]
            assert len(deposits) == 1
            deposit = deposits[0]
            assert deposit.metadata.domain.correlation_id == "audit-trail-dep-9921"

            chain, effects, tree = ch16.trace(deposit.metadata.headers.id)
            command_id = chain[0].metadata.headers.id
            _, command_effects, _ = ch16.trace(command_id)

        assert [m.metadata.headers.type.rsplit(".", 2)[1] for m in chain] == [
            "MakeDeposit",
            "DepositMade",
        ]
        assert effects == []
        assert [m.metadata.headers.id for m in command_effects] == [
            deposit.metadata.headers.id
        ]
        assert tree is not None
        assert tree.message_type.endswith(".OpenAccount.v1")
        assert [child.message_type.rsplit(".", 2)[1] for child in tree.children] == [
            "AccountOpened"
        ]


@pytest.mark.no_test_domain
class TestESTutorialCh17(_ESTutorialBase):
    _chapter_mod = ch17

    def test_dead_letter_queues(self):
        domain = ch17.domain
        with domain.domain_context():
            # The test covers the chapter's domain setup and touches no dead-letter queue.
            account_id = domain.process(
                ch17.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=5000.00,
                )
            )
            domain.process(
                ch17.MakeDeposit(
                    account_id=account_id,
                    amount=25000.00,
                    reference="suspicious-wire",
                )
            )

            account = domain.repository_for(ch17.Account).get(account_id)
            assert account.balance == 30000.00

            stream = f"{ch17.Account.meta_.stream_category}-{account_id}"
            messages = domain.event_store.read(stream)
            assert len(messages) == 2


@pytest.mark.no_test_domain
class TestESTutorialCh18(_ESTutorialBase):
    _chapter_mod = ch18

    def test_monitoring_health(self):
        domain = ch18.domain
        with domain.domain_context():
            # The test checks account and projection state, and no health monitoring.
            account_id = domain.process(
                ch18.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=2000.00,
                )
            )
            domain.process(
                ch18.MakeDeposit(
                    account_id=account_id, amount=500.00, reference="paycheck"
                )
            )

            account = domain.repository_for(ch18.Account).get(account_id)
            assert account.balance == 2500.00

            summary = domain.repository_for(ch18.AccountSummary).get(account_id)
            assert summary.balance == 2500.00
            assert summary.transaction_count == 2


@pytest.mark.no_test_domain
class TestESTutorialCh19(_ESTutorialBase):
    _chapter_mod = ch19

    def test_priority_lanes(self):
        domain = ch19.domain
        with domain.domain_context():
            account_id = domain.process(
                ch19.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=5000.00,
                )
            )
            domain.process(
                ch19.MakeDeposit(
                    account_id=account_id, amount=1000.00, reference="paycheck"
                )
            )

            migration_deposits = [
                {"amount": 100.00, "reference": "migration-batch-001"},
                {"amount": 200.00, "reference": "migration-batch-002"},
                {"amount": 150.00, "reference": "migration-batch-003"},
            ]
            with ch19.processing_priority(ch19.Priority.BULK):
                for item in migration_deposits:
                    domain.process(
                        ch19.MakeDeposit(
                            account_id=account_id,
                            amount=item["amount"],
                            reference=item["reference"],
                        )
                    )

            account = domain.repository_for(ch19.Account).get(account_id)
            assert account.balance == 6450.00  # 5000 + 1000 + 100 + 200 + 150

    @staticmethod
    def _outbox_priorities(run, tmp_path) -> dict[object, int]:
        """Run ``run`` on a fresh copy of the chapter with the outbox on.

        Maps the account number of each ``AccountOpened`` and the amount of
        each ``DepositMade`` to the priority its outbox row carries. With
        priority lanes on, a row below the threshold of 0 goes to the
        backfill stream. A fresh copy keeps the outbox off the shared
        chapter domain.
        """
        # The copy sits in its own folder, because the shared chapter domain
        # has already initialised the chapter's folder.
        copy = tmp_path / "ch19" / "domain.py"
        copy.parent.mkdir()
        shutil.copy(
            DOCS_SRC / "guides/getting-started/es-tutorial/ch19/domain.py", copy
        )
        chapter = load_example("ch19/domain.py", root=tmp_path)
        domain = chapter.domain
        domain.config["enable_outbox"] = True
        domain._initialize()
        with domain.domain_context():
            run(chapter)
            rows = domain._get_outbox_repo("default")._dao.query.all().items
        return {
            row.data.get("account_number") or row.data["amount"]: row.priority
            for row in rows
        }

    def test_migration_runs_at_bulk_priority(self, tmp_path, capsys):
        legacy = [
            {"number": "LEG-001", "name": "Ada Lovelace", "balance": 100.0},
            {"number": "LEG-002", "name": "Alan Turing", "balance": 250.0},
        ]

        priorities = self._outbox_priorities(
            lambda chapter: chapter.migrate_legacy_accounts(legacy), tmp_path
        )

        assert priorities == {"LEG-001": -100, "LEG-002": -100}
        assert capsys.readouterr().out.splitlines() == [
            "Migrated 0 accounts...",
            "Migration complete: 2 accounts queued.",
        ]

    def test_innermost_priority_wins(self, tmp_path):
        def run(chapter):
            vip_id = chapter.domain.process(
                chapter.OpenAccount(
                    account_number="VIP-001",
                    holder_name="Grace Hopper",
                    opening_deposit=10.0,
                )
            )
            chapter.migrate_around_a_vip_deposit(vip_id)
            vip = chapter.domain.repository_for(chapter.Account).get(vip_id)
            assert vip.balance == 1_000_010.0

        priorities = self._outbox_priorities(run, tmp_path)

        # ``migrate_around_a_vip_deposit`` nests a CRITICAL (100) deposit in a BULK (-100) block.
        assert priorities == {
            "VIP-001": 0,
            "MIGR-001": -100,
            1_000_000.0: 100,
            "MIGR-002": -100,
        }

    def test_per_command_priority(self, tmp_path):
        def run(chapter):
            account_id = chapter.open_migrated_account()
            chapter.domain.process(
                chapter.MakeDeposit(account_id=account_id, amount=5.0)
            )

        priorities = self._outbox_priorities(run, tmp_path)

        assert priorities == {"MIGR-001": -100, 5.0: 0}


@pytest.mark.no_test_domain
class TestESTutorialCh20(_ESTutorialBase):
    _chapter_mod = ch20

    def test_rebuilding_projections(self):
        domain = ch20.domain
        with domain.domain_context():
            account_id = domain.process(
                ch20.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=1000.00,
                )
            )
            domain.process(
                ch20.MakeDeposit(
                    account_id=account_id, amount=500.00, reference="paycheck"
                )
            )
            domain.process(
                ch20.MakeWithdrawal(
                    account_id=account_id, amount=200.00, reference="groceries"
                )
            )

            result = domain.rebuild_projection(ch20.AccountSummary)
            assert result.success

            rebuilt_summary = domain.repository_for(ch20.AccountSummary).get(account_id)
            assert rebuilt_summary.balance == 1300.00
            assert rebuilt_summary.transaction_count == 3

    def test_rebuild_function_replays_every_event(self, capsys):
        domain = ch20.domain
        with domain.domain_context():
            account_id = domain.process(
                ch20.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=1000.00,
                )
            )
            domain.process(ch20.MakeDeposit(account_id=account_id, amount=500.00))
            domain.process(ch20.MakeWithdrawal(account_id=account_id, amount=200.00))
        capsys.readouterr()

        result = ch20.rebuild_account_summaries()

        assert result.success
        assert (result.events_dispatched, result.events_skipped) == (3, 0)
        assert capsys.readouterr().out == (
            "Rebuilt 'AccountSummary': 3 events processed, 0 skipped\n"
        )
        with domain.domain_context():
            summary = domain.repository_for(ch20.AccountSummary).get(account_id)
            assert summary.balance == 1300.00


@pytest.mark.no_test_domain
class TestESTutorialCh21(_ESTutorialBase):
    _chapter_mod = ch21

    def test_event_store_database(self):
        domain = ch21.domain
        with domain.domain_context():
            account_id = domain.process(
                ch21.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=1000.00,
                )
            )
            domain.process(
                ch21.MakeDeposit(
                    account_id=account_id, amount=500.00, reference="paycheck"
                )
            )
            domain.process(
                ch21.MakeWithdrawal(
                    account_id=account_id, amount=200.00, reference="rent"
                )
            )

            stream = f"{ch21.Account.meta_.stream_category}-{account_id}"
            messages = domain.event_store.read(stream)
            assert len(messages) == 3

            first_msg = messages[0]
            assert hasattr(first_msg, "metadata")
            assert first_msg.metadata.headers.type is not None

            account = domain.repository_for(ch21.Account).get(account_id)
            assert account.balance == 1300.00  # 1000 + 500 - 200


@pytest.mark.no_test_domain
class TestESTutorialCh22(_ESTutorialBase):
    _chapter_mod = ch22

    def test_the_full_picture(self):
        domain = ch22.domain
        with domain.domain_context():
            alice_id = domain.process(
                ch22.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=10000.00,
                )
            )
            bob_id = domain.process(
                ch22.OpenAccount(
                    account_number="ACC-002",
                    holder_name="Bob Smith",
                    opening_deposit=5000.00,
                )
            )

            domain.process(
                ch22.MakeDeposit(account_id=alice_id, amount=2000.00, reference="bonus")
            )

            account_repo = domain.repository_for(ch22.Account)
            alice = account_repo.get(alice_id)
            bob = account_repo.get(bob_id)
            assert alice.balance == 12000.00
            assert bob.balance == 5000.00

            summary_repo = domain.repository_for(ch22.AccountSummary)
            alice_summary = summary_repo.get(alice_id)
            assert alice_summary.balance == 12000.00
            assert alice_summary.transaction_count == 2

            fact_stream = f"{ch22.Account.meta_.stream_category}-fact-{alice_id}"
            fact_messages = domain.event_store.read(fact_stream)
            assert len(fact_messages) == 2
            last_fact = fact_messages[-1].to_domain_object()
            assert last_fact.balance == 12000.00

            transfer_id = domain.process(
                ch22.InitiateTransfer(
                    source_account_id=alice_id,
                    destination_account_id=bob_id,
                    amount=3000.00,
                )
            )
            transfer = domain.repository_for(ch22.Transfer).get(transfer_id)
            assert transfer.status == "COMPLETED"
            assert account_repo.get(alice_id).balance == 9000.00
            assert account_repo.get(bob_id).balance == 8000.00

    def _open(self, domain, number: str, opening_deposit: float) -> str:
        return domain.process(
            ch22.OpenAccount(
                account_number=number,
                holder_name=number,
                opening_deposit=opening_deposit,
            )
        )

    def test_transfer_to_a_closed_account_fails_and_restores_the_source(self):
        domain = ch22.domain
        with domain.domain_context():
            source_id = self._open(domain, "ACC-001", 1000.00)
            destination_id = self._open(domain, "ACC-002", 0.00)
            domain.process(ch22.CloseAccount(account_id=destination_id))

            transfer_id = domain.process(
                ch22.InitiateTransfer(
                    source_account_id=source_id,
                    destination_account_id=destination_id,
                    amount=300.00,
                )
            )

            transfer = domain.repository_for(ch22.Transfer).get(transfer_id)
            assert transfer.status == "FAILED"
            account_repo = domain.repository_for(ch22.Account)
            assert account_repo.get(source_id).balance == 1000.00
            assert account_repo.get(destination_id).balance == 0.00

    def test_transfer_with_insufficient_funds_fails_and_moves_nothing(self):
        domain = ch22.domain
        with domain.domain_context():
            source_id = self._open(domain, "ACC-001", 100.00)
            destination_id = self._open(domain, "ACC-002", 50.00)

            transfer_id = domain.process(
                ch22.InitiateTransfer(
                    source_account_id=source_id,
                    destination_account_id=destination_id,
                    amount=300.00,
                )
            )

            transfer = domain.repository_for(ch22.Transfer).get(transfer_id)
            assert transfer.status == "FAILED"
            account_repo = domain.repository_for(ch22.Account)
            assert account_repo.get(source_id).balance == 100.00
            assert account_repo.get(destination_id).balance == 50.00

    def _initiate(self, domain, source_id: str, destination_id: str) -> None:
        domain.process(
            ch22.InitiateTransfer(
                source_account_id=source_id,
                destination_account_id=destination_id,
                amount=500.00,
            )
        )

    @pytest.mark.parametrize("missing", ["source", "destination"])
    def test_transfer_naming_a_missing_account_is_rejected(self, missing):
        domain = ch22.domain
        with domain.domain_context():
            account_id = self._open(domain, "ACC-001", 10000.00)
            ids = {"source": account_id, "destination": account_id}
            ids[missing] = "no-such-account"

            with pytest.raises(ObjectNotFoundError, match="no-such-account"):
                self._initiate(domain, ids["source"], ids["destination"])

            account = domain.repository_for(ch22.Account).get(account_id)
            assert account.balance == 10000.00
            event_types = _event_types(domain)
            assert "Fidelis.TransferInitiated.v1" not in event_types
            assert "Fidelis.WithdrawalMade.v1" not in event_types

    def test_report_follows_the_account(self):
        domain = ch22.domain
        with domain.domain_context():
            account_id = domain.process(
                ch22.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=1000.00,
                )
            )
            handler = ch22.AccountReportHandler()
            handler.on_account_fact_event(
                latest_fact_event(domain, ch22.Account, account_id)
            )
            reports = domain.repository_for(ch22.AccountReport)
            assert reports.get(account_id).balance == 1000.00

            domain.process(
                ch22.MakeDeposit(account_id=account_id, amount=500.00, reference="pay")
            )
            handler.on_account_fact_event(
                latest_fact_event(domain, ch22.Account, account_id)
            )

            report = reports.get(account_id)
            assert (
                report.account_number,
                report.holder_name,
                report.balance,
                report.status,
            ) == ("ACC-001", "Alice Johnson", 1500.00, "ACTIVE")

    def test_report_handler_lets_a_load_failure_propagate(self, monkeypatch):
        domain = ch22.domain
        with domain.domain_context():
            account_id = domain.process(
                ch22.OpenAccount(
                    account_number="ACC-001",
                    holder_name="Alice Johnson",
                    opening_deposit=1000.00,
                )
            )
            fact = latest_fact_event(domain, ch22.Account, account_id)
            handler = ch22.AccountReportHandler()
            handler.on_account_fact_event(fact)
            fail_repository_loads(
                monkeypatch, domain.repository_for(ch22.AccountReport)
            )

            with pytest.raises(ConnectionError, match="database unavailable"):
                handler.on_account_fact_event(fact)
