"""``protean upgrade`` leaves no ``register()`` call for an abstract class."""

import pytest

from tests.support.upgrade_cases import run

IMPORTS = "from protean import Aggregate\n"


def _upgrade(tmp_path, text):
    return run(tmp_path, {"shop.py": IMPORTS + text}, None)


@pytest.mark.parametrize(
    "call",
    [
        "test_domain.register(Record, abstract=True)",
        "test_domain.register(Record, abstract=True, stream_category='records')",
        "test_domain.aggregate(Record, abstract=True)",
    ],
)
def test_the_call_that_makes_a_class_abstract_goes(tmp_path, call):
    result = _upgrade(
        tmp_path,
        "class Record(Aggregate):\n    label: str\n\n\n"
        f"def test_record(test_domain):\n    {call}\n    test_domain.init()\n",
    )

    text = result.after["shop.py"]
    assert result.exit_code == 0, result.output
    assert "class Record(Aggregate, abstract=True" in text
    assert "(Record" not in text.replace("class Record", "")
    assert "def test_record(test_domain):\n    test_domain.init()\n" in text


def test_a_call_for_a_class_whose_statement_is_abstract_goes(tmp_path):
    result = _upgrade(
        tmp_path,
        "class Record(Aggregate, abstract=True):\n    label: str\n\n\n"
        "def test_record(test_domain):\n"
        "    test_domain.register(Record, stream_category='records')\n"
        "    test_domain.init()\n",
    )

    text = result.after["shop.py"]
    assert "class Record(Aggregate, stream_category='records', abstract=True):" in text
    assert "test_domain.register(" not in text


def test_a_concrete_class_keeps_its_call(tmp_path):
    result = _upgrade(
        tmp_path,
        "class Record(Aggregate):\n    label: str\n\n\n"
        "def test_record(test_domain):\n"
        "    test_domain.register(Record, abstract=False)\n",
    )

    assert "class Record(Aggregate, abstract=False):" in result.after["shop.py"]
    assert result.has("test_domain.register(Record)")


def test_a_call_with_an_unsettled_option_stays(tmp_path):
    text = (
        "FLAG = bool(1)\n\n\nclass Record(Aggregate):\n    label: str\n\n\n"
        "def test_record(test_domain):\n"
        "    test_domain.register(Record, abstract=FLAG)\n"
    )
    result = _upgrade(tmp_path, text)

    assert result.exit_code == 1
    assert result.after["shop.py"] == IMPORTS + text
    reason = result.at("test_domain.register(")["OLD_REGISTER_OPTIONS"]
    assert reason.startswith("Left unchanged: the command cannot tell whether Record")


def test_two_calls_for_one_class_become_one(tmp_path):
    result = _upgrade(
        tmp_path,
        "class Record(Aggregate):\n    label: str\n\n\n"
        "def test_record(test_domain):\n"
        "    test_domain.register(Record, stream_category='records')\n"
        "    test_domain.aggregate(Record)\n"
        "    test_domain.init()\n",
    )

    text = result.after["shop.py"]
    assert "class Record(Aggregate, stream_category='records'):" in text
    assert text.count("test_domain.register(Record)") == 1
    assert "test_domain.aggregate(" not in text
