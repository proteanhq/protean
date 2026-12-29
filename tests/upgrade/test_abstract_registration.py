"""``protean upgrade`` writes no ``register()`` call for an abstract class."""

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


RECORD = "class Record(Aggregate):\n    label: str\n\n\n"


def test_a_decorator_that_makes_a_class_abstract_adds_no_call(tmp_path):
    result = _upgrade(
        tmp_path,
        "def test_record(test_domain):\n"
        "    @test_domain.aggregate(abstract=True)\n"
        "    class Record:\n        label: str\n\n"
        "    test_domain.init()\n",
    )

    text = result.after["shop.py"]
    assert result.exit_code == 0, result.output
    assert "class Record(Aggregate, abstract=True):" in text
    assert "register(" not in text


@pytest.mark.parametrize(
    "calls",
    [
        ["test_domain.register(Record, abstract=True)", "test_domain.register(Record)"],
        ["test_domain.register(Record)", "test_domain.register(Record, abstract=True)"],
    ],
    ids=["abstract_first", "plain_first"],
)
def test_a_class_that_another_call_registers_does_not_become_abstract(tmp_path, calls):
    text = RECORD + "\n\n".join(
        f"def test_{number}(test_domain):\n    {call}\n"
        for number, call in enumerate(calls)
    )
    result = _upgrade(tmp_path, text)

    assert result.exit_code == 1
    assert result.after["shop.py"] == IMPORTS + text
    reason = result.at(
        calls[calls.index("test_domain.register(Record, abstract=True)")]
    )
    assert reason["OLD_REGISTER_OPTIONS"].startswith(
        "Left unchanged: another call registers Record with no options"
    )


def test_a_decorated_class_that_a_call_registers_does_not_become_abstract(tmp_path):
    text = (
        "def test_record(test_domain):\n"
        "    @test_domain.aggregate(abstract=True)\n"
        "    class Record:\n        label: str\n\n"
        "    test_domain.register(Record)\n"
    )
    result = _upgrade(tmp_path, text)

    assert result.exit_code == 1
    assert result.after["shop.py"] == IMPORTS + text
    (reason,) = result.at("@test_domain.aggregate(").values()
    assert "another call registers Record" in reason


@pytest.mark.parametrize("value", ["1", "0", "None", "'yes'"])
@pytest.mark.parametrize("folder", [False, True])
def test_a_constant_that_a_class_statement_refuses_stays(tmp_path, value, folder):
    if folder:
        call, before = f"shop.register(Record, abstract={value})", SHOP
    else:
        call, before = f"test_domain.register(Record, abstract={value})", ""
    text = f"{before}{RECORD}def register(test_domain):\n    {call}\n"
    result = _upgrade(tmp_path, text)

    assert result.exit_code == 1
    assert result.after["shop.py"] == IMPORTS + text
    reason = result.at(call)["OLD_REGISTER_OPTIONS"]
    assert "Write `abstract=True` or `abstract=False`" in reason


SHOP = "from protean import Domain\n\nshop = Domain(name='Shop')\n\n\n"
FLAG = "FLAG = bool(1)\n\n\n"


@pytest.mark.parametrize(
    ("text", "statement"),
    [
        (
            SHOP
            + FLAG
            + "@shop.aggregate(abstract=FLAG)\nclass Record:\n    label: str\n",
            "class Record(Aggregate, abstract=FLAG):",
        ),
        (
            SHOP + FLAG + RECORD + "shop.register(Record, abstract=FLAG)\n",
            "class Record(Aggregate, abstract=FLAG):",
        ),
    ],
    ids=["decorator", "call_in_a_domain_folder"],
)
def test_an_unsettled_option_moves_when_no_call_stays(tmp_path, text, statement):
    result = _upgrade(tmp_path, text)

    assert result.exit_code == 0, result.output
    assert result.has(statement)
    assert "register(" not in result.after["shop.py"]


def test_an_unsettled_option_moves_when_the_class_states_its_domain(tmp_path):
    modules = {
        "domain/shop.py": SHOP,
        "app.py": (
            "from protean import Aggregate\n\nfrom domain.shop import shop\n\n"
            "FLAG = bool(1)\n\n\n"
            "@shop.aggregate\nclass Record:\n    label: str\n\n\n"
            "shop.register(Record, abstract=FLAG)\n"
        ),
    }
    result = run(tmp_path, modules, None)

    assert result.exit_code == 0, result.output
    assert result.has("class Record(Aggregate, domain=shop, abstract=FLAG):", "app.py")
    assert "register(" not in result.after["app.py"]


@pytest.mark.parametrize("domain", ["shop", "test_domain"])
def test_an_abstract_class_that_states_its_domain_loses_its_other_call(
    tmp_path, domain
):
    modules = {
        "domain/shop.py": SHOP,
        "app.py": (
            "from protean import Aggregate\n\nfrom domain.shop import shop\n\n\n"
            "@shop.aggregate(abstract=True)\nclass Record:\n    label: str\n\n\n"
            f"def register(test_domain):\n    {domain}.register(Record)\n"
        ),
    }
    result = run(tmp_path, modules, None)

    assert result.exit_code == 0, result.output
    assert result.has("class Record(Aggregate, domain=shop, abstract=True):", "app.py")
    assert "register(Record)" not in result.after["app.py"]


def test_an_unsettled_option_stays_when_another_call_stays(tmp_path):
    text = (
        f"{SHOP}{FLAG}{RECORD}shop.register(Record, abstract=FLAG)\n\n\n"
        "def test_record(test_domain):\n    test_domain.register(Record)\n"
    )
    result = _upgrade(tmp_path, text)

    assert result.exit_code == 1
    assert result.after["shop.py"] == IMPORTS + text
    reason = result.at("shop.register(")["OLD_REGISTER_OPTIONS"]
    assert reason.startswith("Left unchanged: the command cannot tell whether Record")


def test_an_unsettled_option_stays_when_a_domain_of_another_folder_registers(tmp_path):
    modules = {
        "shop/domain.py": SHOP,
        "billing/domain.py": SHOP.replace("shop", "billing"),
        "shop/record.py": (
            f"{IMPORTS}\nfrom billing.domain import billing\n"
            f"from shop.domain import shop\n\n{FLAG}{RECORD}"
            "shop.register(Record, abstract=FLAG)\nbilling.register(Record)\n"
        ),
    }
    result = run(tmp_path, modules, None)

    assert result.exit_code == 1
    assert result.after == modules
    reason = result.at("shop.register(", "shop/record.py")["OLD_REGISTER_OPTIONS"]
    assert reason.startswith("Left unchanged: the command cannot tell whether Record")


def test_an_unsettled_option_moves_when_the_domain_makes_another_call_unneeded(
    tmp_path,
):
    modules = {
        "domain/shop.py": SHOP,
        "app.py": (
            "from protean import Aggregate\n\nfrom domain.shop import shop\n\n"
            "FLAG = bool(1)\n\n\n"
            "@shop.aggregate(abstract=FLAG)\nclass Record:\n    label: str\n\n\n"
            "shop.register(Record)\n"
        ),
    }
    result = run(tmp_path, modules, None)

    assert result.exit_code == 0, result.output
    assert result.has("class Record(Aggregate, domain=shop, abstract=FLAG):", "app.py")
    assert "register(" not in result.after["app.py"]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("def test_records(test_domain):\n{0}{1}", "def test_records(test_domain):\n"),
        (
            "def test_records(test_domain):\n    if test_domain:\n        pass\n"
            + "    else:\n    {0}    {1}",
            "    else:\n    ",
        ),
    ],
    ids=["function", "else_block"],
)
def test_a_block_that_loses_every_call_keeps_a_body(tmp_path, before, after):
    calls = [
        f"    test_domain.register({name}, abstract=True)\n"
        for name in ("Record", "Entry")
    ]
    result = _upgrade(
        tmp_path,
        RECORD + RECORD.replace("Record", "Entry") + before.format(*calls),
    )

    text = result.after["shop.py"]
    assert result.exit_code == 0, result.output
    assert "class Record(Aggregate, abstract=True):" in text
    assert "class Entry(Aggregate, abstract=True):" in text
    assert text.endswith(f"{after}    pass\n")


def test_the_listed_fix_says_an_abstract_class_leaves_the_registry(tmp_path):
    call = "test_domain.register(Record, abstract=True)"
    text = f"{RECORD}def test_record(test_domain):\n    {call}\n"

    fix = _upgrade(tmp_path, text).at(call)["OLD_REGISTER_OPTIONS"]

    assert fix.endswith("so the domain's registry no longer holds it.")
