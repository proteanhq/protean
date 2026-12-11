"""Custom lint rules that the lint tests load by dotted path."""


def good_rule(ir: dict) -> list[dict]:
    return [
        {
            "code": "CUSTOM_CHECK",
            "element": "test.element",
            "level": "info",
            "message": "Custom rule found something",
        }
    ]


def multi_result_rule(ir: dict) -> list[dict]:
    return [
        {
            "code": "CUSTOM_A",
            "element": "test.a",
            "level": "warning",
            "message": "First custom finding",
        },
        {
            "code": "CUSTOM_B",
            "element": "test.b",
            "level": "info",
            "message": "Second custom finding",
        },
    ]


def empty_rule(ir: dict) -> list[dict]:
    return []


def raising_rule(ir: dict) -> list[dict]:
    raise RuntimeError("Something went wrong in the rule")


def bad_return_type(ir: dict) -> str:
    return "not a list"


def missing_keys_rule(ir: dict) -> list[dict]:
    return [{"code": "PARTIAL", "message": "missing element and level"}]


def bad_level_rule(ir: dict) -> list[dict]:
    return [
        {
            "code": "BAD_LEVEL",
            "element": "test.element",
            "level": "critical",
            "message": "Invalid level value",
        }
    ]


def error_level_rule(ir: dict) -> list[dict]:
    return [
        {
            "code": "CUSTOM_ERROR",
            "element": "test.element",
            "level": "error",
            "message": "Custom rules cannot use error level",
        }
    ]


def non_dict_item_rule(ir: dict) -> list[dict]:
    return ["not a dict"]


def repeated_code_rule(ir: dict) -> list[dict]:
    """Return findings that carry only the required keys.

    The suppression stage must accept a finding with no ``category``, ``rule``
    or ``suggestion``, and still apply the ``[lint].suppressions`` allow-list.
    """
    return [
        {
            "code": "REPEATED",
            "element": f"test.element{i}",
            "level": "info",
            "message": f"Repeated finding {i}",
        }
        for i in range(3)
    ]


# The elements are out of ``(code, element)`` order. The allow-list sorts
# findings with ``survivors.sort(...)`` and then grandfathers the first N. A
# broken sort would change the grandfathered set.
SCRAMBLED_ELEMENTS = ["test.z", "test.a", "test.q", "test.b", "test.k"]


def scrambled_code_rule(ir: dict) -> list[dict]:
    return [
        {
            "code": "SCRAMBLED",
            "element": element,
            "level": "info",
            "message": "Scrambled finding",
        }
        for element in SCRAMBLED_ELEMENTS
    ]
