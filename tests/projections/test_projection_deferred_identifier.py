"""An identifier whose annotation resolves only at ``Domain.init()`` is the element's only identifier."""

import pytest

from protean import Aggregate, Projection
from protean.exceptions import NotSupportedError
from protean.fields import field
from protean.utils.reflection import _FIELDS, id_field


class Ledger(Projection):
    code: "LedgerCode" = field(identifier=True, max_length=20)
    name: str = field()


class Account(Aggregate):
    code: "LedgerCode" = field(identifier=True, max_length=20)
    name: str = field()


class Base(Projection):
    name: str = field()


class Pair(Base):
    pair_id: "LedgerCode" = field(identifier=True, max_length=20)


LedgerCode = str


@pytest.mark.parametrize("element", [Ledger, Account])
def test_a_subclass_path_element_gets_no_added_id(test_domain, element):
    test_domain.register(element)
    test_domain.init(traverse=False)

    assert "id" not in getattr(element, _FIELDS)
    assert id_field(element).field_name == "code"


def test_a_decorated_projection_gets_no_added_id(test_domain):
    @test_domain.projection
    class Summary:
        # ``SummaryCode`` is bound only during ``init()``, so the field is deferred.
        code: "SummaryCode" = field(identifier=True, max_length=20)  # noqa: F821
        name: str = field()

    globals()["SummaryCode"] = str
    try:
        test_domain.init(traverse=False)
    finally:
        del globals()["SummaryCode"]

    assert "id" not in getattr(Summary, _FIELDS)
    assert id_field(Summary).field_name == "code"


def test_a_deferred_identifier_under_a_base_with_the_added_id_raises(test_domain):
    test_domain.register(Pair)

    with pytest.raises(NotSupportedError) as exc:
        test_domain.init(traverse=False)

    assert str(exc.value) == (
        "`Pair` has more than one identifier field: `id`, `pair_id`. "
        "An element has one identifier."
    )


@pytest.mark.parametrize("base", [Projection, Aggregate])
def test_a_deferred_identifier_named_id_builds(test_domain, base):
    class Keyed(base):
        # ``KeyedCode`` is bound only during ``init()``, so the field is deferred.
        id: "KeyedCode" = field(identifier=True, max_length=20)  # noqa: F821
        name: str = field()

    test_domain.register(Keyed)
    globals()["KeyedCode"] = str
    try:
        test_domain.init(traverse=False)
    finally:
        del globals()["KeyedCode"]

    assert id_field(Keyed).field_name == "id"


@pytest.mark.parametrize("base", [Projection, Aggregate])
def test_an_abstract_element_skips_the_identifier_count(test_domain, base):
    class Keyed(base, abstract=True):
        # ``KeyedCode`` is bound only during ``init()``, so the field is deferred.
        code: "KeyedCode" = field(identifier=True)  # noqa: F821

    test_domain.register(Keyed, abstract=True)
    globals()["KeyedCode"] = str
    try:
        test_domain.init(traverse=False)
    finally:
        del globals()["KeyedCode"]

    assert getattr(Keyed, _FIELDS)["code"].identifier
