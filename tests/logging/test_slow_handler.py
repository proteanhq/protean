import logging
import time
from uuid import uuid4

import pytest

from protean import Aggregate, Command, CommandHandler
from protean.fields import auto, field
from protean.utils.logging import _get_slow_handler_threshold
from protean.utils.mixins import handle


class Item(Aggregate):
    item_id: str = auto(identifier=True)
    name: str | None = None


class CreateItem(Command, part_of=Item):
    item_id: str = field(identifier=True)
    name: str | None = None


class SlowHandler(CommandHandler, part_of=Item):
    @handle(CreateItem)
    def handle_create(self, command: CreateItem) -> None:
        # 60 ms exceeds the 10 ms threshold that TestSlowHandlerWarningEmitted sets.
        time.sleep(0.06)


class FastHandler(CommandHandler, part_of=Item):
    @handle(CreateItem)
    def handle_create(self, command: CreateItem) -> None:
        pass


def _access_records(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "protean.access"]


def _perf_records(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "protean.perf"]


class TestSlowHandlerWarningEmitted:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.config["logging"]["slow_handler_threshold_ms"] = 10
        test_domain.register(Item)
        test_domain.register(CreateItem)
        test_domain.register(SlowHandler)
        test_domain.init(traverse=False)

    def test_slow_handler_warning_emitted(self, test_domain, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            with caplog.at_level(logging.DEBUG, logger="protean.perf"):
                test_domain.process(CreateItem(item_id=str(uuid4()), name="Slow Item"))

        access_recs = _access_records(caplog)
        assert len(access_recs) >= 1
        slow_access = [r for r in access_recs if r.status == "slow"]
        assert len(slow_access) >= 1
        assert slow_access[0].levelno == logging.WARNING
        assert slow_access[0].duration_ms > 10

        perf_recs = _perf_records(caplog)
        slow_perf = [r for r in perf_recs if "slow_handler" in r.getMessage()]
        assert len(slow_perf) >= 1
        assert slow_perf[0].levelno == logging.WARNING
        assert slow_perf[0].duration_ms > 10


class TestFastHandlerNoSlowWarning:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.config["logging"]["slow_handler_threshold_ms"] = 10
        test_domain.register(Item)
        test_domain.register(CreateItem)
        test_domain.register(FastHandler)
        test_domain.init(traverse=False)

    def test_fast_handler_no_slow_warning(self, test_domain, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            with caplog.at_level(logging.DEBUG, logger="protean.perf"):
                test_domain.process(CreateItem(item_id=str(uuid4()), name="Fast Item"))

        access_recs = _access_records(caplog)
        assert len(access_recs) >= 1
        assert access_recs[0].status == "ok"
        assert access_recs[0].levelno == logging.INFO

        perf_recs = _perf_records(caplog)
        slow_perf = [r for r in perf_recs if "slow_handler" in r.getMessage()]
        assert len(slow_perf) == 0


class TestThresholdDefaultIs500ms:
    def test_threshold_default_is_500ms(self, test_domain):
        # The test_domain fixture sets the threshold to 0. Remove it to read the default.
        test_domain.config["logging"].pop("slow_handler_threshold_ms")

        assert _get_slow_handler_threshold() == 500

    @pytest.mark.parametrize(
        "threshold", ["abc", "", None, pytest.param(10**400, id="too-large")]
    )
    def test_a_value_that_does_not_convert_to_a_float_gives_500(
        self, test_domain, threshold
    ):
        test_domain.config["logging"]["slow_handler_threshold_ms"] = threshold

        assert _get_slow_handler_threshold() == 500


class TestThresholdZeroDisablesSlowDetection:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.config["logging"]["slow_handler_threshold_ms"] = 0
        test_domain.register(Item)
        test_domain.register(CreateItem)
        test_domain.register(SlowHandler)
        test_domain.init(traverse=False)

    def test_threshold_zero_disables_slow_detection(self, test_domain, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.access"):
            with caplog.at_level(logging.DEBUG, logger="protean.perf"):
                test_domain.process(
                    CreateItem(item_id=str(uuid4()), name="No Slow Check")
                )

        access_recs = _access_records(caplog)
        assert len(access_recs) >= 1
        assert access_recs[0].status == "ok"
        assert access_recs[0].levelno == logging.INFO

        perf_recs = _perf_records(caplog)
        slow_perf = [r for r in perf_recs if "slow_handler" in r.getMessage()]
        assert len(slow_perf) == 0
